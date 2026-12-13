
        // ==========================================
        // LaTeX BATCH IMPORT & AI PARSE JS LOGIC
        // ==========================================
        let batchSelectedImages = [];
        let parsedQuestionsData = [];
        let parsedQuestionsGeneration = 0;
        let retainedDocumentResult = null;

        function stopDocumentResultRetention() {
            if (retainedDocumentResult?.timer) clearInterval(retainedDocumentResult.timer);
            retainedDocumentResult = null;
        }

        function refreshDocumentResultRetention() {
            const lease = retainedDocumentResult;
            if (!lease) return;
            const workspace = document.getElementById('importWorkspaceSection');
            const active = lease.generation === parsedQuestionsGeneration
                && window.currentPdfTaskId === lease.taskId
                && parsedQuestionsData.some(question => !question.saved)
                && (!workspace || (!workspace.hidden && !workspace.classList.contains('hidden')));
            if (!active) {
                if (lease.timer) clearInterval(lease.timer);
                lease.timer = null;
                return;
            }
            if (lease.pending) return;
            lease.pending = true;
            fetch(`/api/tasks/${encodeURIComponent(lease.taskId)}/retain`, { method: 'POST' })
                .then(response => {
                    if ((response.status === 404 || response.status === 410)
                            && retainedDocumentResult === lease) stopDocumentResultRetention();
                })
                .catch(() => {})
                .finally(() => { lease.pending = false; });
            if (!lease.timer) lease.timer = setInterval(refreshDocumentResultRetention, 60000);
        }

        function startDocumentResultRetention(taskId) {
            stopDocumentResultRetention();
            retainedDocumentResult = { taskId, generation: parsedQuestionsGeneration, timer: null, pending: false };
            refreshDocumentResultRetention();
        }

        const parsedQuestionSaveInFlight = new Map();
        let parsedBatchSaveInFlight = null;
        const parsedDuplicateResults = new Map();
        const parsedDuplicateSnapshots = new Map();
        let parsedDuplicateCheckSerial = 0;
        let parsedDuplicateCheckStatus = 'idle';
        let parsedDuplicateIndexStatus = null;
        let parsedDuplicateSummaryVisible = false;
        let parsedDuplicateActiveIndices = [];
        let parsedDuplicateReviewResolver = null;
        let parsedDuplicateCandidateObserver = null;
        let parsedDuplicateCandidateRenderJobs = new WeakMap();
        let parsedDuplicateCandidateFallbackQueue = [];
        let parsedDuplicateCandidateFallbackFrame = null;
        let parsedDuplicateCandidateRenderGeneration = 0;

        // Source comparison is optional evidence, never an import permission
        // gate. Model-verification labels still belong to the exact snapshot;
        // re-rendering or undoing an edit must not revive a revoked claim.
        const parsedSourceVisionVerifications = new WeakMap();
        const parsedSourceReviewSnapshots = new WeakMap();
        let parsedSourceReviewReport = null;
        const parsedFigureReviewEdits = new WeakSet();
        let parsedFigureReviewReport = null;

        function parsedSourceReviewSnapshot(index, q = parsedQuestionsData[index]) {
            const card = document.getElementById(`parsed-card-${index}`);
            const content = card?.__sourceQuestion === q ? card.querySelector('.card-content-textarea') : null;
            const answer = card?.__sourceQuestion === q ? card.querySelector('.card-answer-textarea') : null;
            return JSON.stringify([
                String(content ? content.value : (q?.content || '')),
                String(answer ? answer.value : (q?.answer_markdown || ''))
            ]);
        }

        function parsedQuestionWasVisionVerified(q) {
            return q?.source_review?.required === false && q.source_review.verified_by === 'vision';
        }

        function parsedSourceVerificationLabel(q) {
            return q?.source_review?.verification?.document_type === 'docx' ? '原文' : '原页';
        }

        function parsedQuestionHasSourceReview(q) {
            return q?.source_review?.required === true || parsedQuestionWasVisionVerified(q);
        }

        function parsedQuestionNeedsSourceReview(index, q = parsedQuestionsData[index]) {
            if (!parsedQuestionHasSourceReview(q)) return false;
            const card = document.getElementById(`parsed-card-${index}`);
            const currentCard = card && card.__sourceQuestion === q;
            const snapshot = currentCard ? parsedSourceReviewSnapshot(index, q)
                : JSON.stringify([String(q?.content || ''), String(q?.answer_markdown || '')]);
            if (currentCard && parsedQuestionWasVisionVerified(q) && parsedSourceVisionVerifications.has(q)
                && parsedSourceVisionVerifications.get(q) !== snapshot) {
                parsedSourceVisionVerifications.set(q, null);
            }
            const autoVerified = parsedQuestionWasVisionVerified(q) && parsedSourceVisionVerifications.get(q) === snapshot;
            // This reports evidence state only; it is never a prerequisite
            // for selecting, importing, or explicitly requesting AI answers.
            return q.source_review.required === true || !autoVerified;
        }

        function renderCurrentParsedCardPreview(index) {
            const card = document.getElementById(`parsed-card-${index}`);
            if (!card) return;
            const [content, answer] = JSON.parse(parsedSourceReviewSnapshot(index));
            renderParsedCardPreview(card, content, answer);
        }

        function parsedSourceReviewDisplay(index, q = parsedQuestionsData[index], report = parsedSourceReviewReport) {
            const review = q?.source_review || {};
            const snapshot = parsedSourceReviewSnapshot(index, q);
            if (parsedSourceReviewSnapshots.has(q) && parsedSourceReviewSnapshots.get(q) !== snapshot) {
                parsedSourceReviewSnapshots.set(q, null);
            }
            const edited = parsedSourceReviewSnapshots.has(q) && parsedSourceReviewSnapshots.get(q) === null;
            const confirmed = !edited && parsedQuestionWasVisionVerified(q)
                && parsedSourceVisionVerifications.get(q) === snapshot;
            const attempt = confirmed ? review.verification : review.verification_attempt;
            const decision = attempt?.decision;
            const evidence = typeof attempt?.evidence === 'string' ? attempt.evidence.trim() : '';
            const originalReasons = Array.isArray(review.reasons)
                ? review.reasons.filter(reason => typeof reason === 'string' && reason.trim()) : [];
            if (edited) return {state: 'edited', label: '内容已修改 · 查看旧核验记录',
                explanation: '题文已发生变化，旧核验结论仅供参考，不会因此再次调用核验模型。',
                reasons: ['内容已修改，先前的自动核验仅适用于旧内容。']};
            if (confirmed) return {state: 'confirmed', label: `查看${parsedSourceVerificationLabel(q)}自动核验记录`,
                explanation: '识图模型已对照原文确认本题，以下保留核验前的记录与确认依据。',
                reasons: evidence ? [evidence] : originalReasons};
            if (evidence && ['different', 'uncertain'].includes(decision)) {
                return decision === 'different'
                    ? {state: 'different', label: '模型发现差异 · 查看具体位置',
                        explanation: '视觉核验发现以下差异，请结合原文查看；仍可编辑和导入。', reasons: [evidence]}
                    : {state: 'uncertain', label: '模型尚无法确认 · 查看原因',
                        explanation: '视觉核验未能作出明确判断，以下说明无法确认的地方；不表示已经发现错误。', reasons: [evidence]};
            }
            const verification = sourceVerificationForReport(report);
            const diagnostic = [
                ...(Array.isArray(verification?.invalid_items) ? verification.invalid_items : []),
                ...(Array.isArray(verification?.skipped_reasons) ? verification.skipped_reasons : []),
            ].find(item => item?.question_index === index && typeof item.reason === 'string' && item.reason.trim());
            const reasons = [...new Set([...(diagnostic ? [diagnostic.reason.trim()] : []), ...originalReasons])];
            return {state: 'not_checked', label: '未完成视觉核验 · 查看提取说明',
                explanation: verification?.status === 'disabled'
                    ? '本次未启用视觉核验，以下是本地提取时的疑点，不是模型确认的错误。'
                    : '本题尚无可采用的视觉核验结论，以下是未完成原因或本地提取疑点，不是模型确认的错误。',
                reasons};
        }

        function parsedSourceRepairSummary(q) {
            const repair = q?.source_review?.repair;
            if (!repair || typeof repair !== 'object') return '';
            const attempts = Number.isSafeInteger(repair.attempts) && repair.attempts > 0 ? repair.attempts : 0;
            const reason = typeof repair.reason === 'string' && repair.reason.trim() ? repair.reason.trim() : '';
            if (repair.status === 'confirmed') return parsedQuestionWasVisionVerified(q)
                ? `自动修复后已核验${attempts ? `（尝试 ${attempts} 轮）` : ''}。` : '';
            if (!['exhausted', 'stopped', 'failed'].includes(repair.status)) return '';
            return (attempts ? `已尝试自动修复 ${attempts} 轮，` : '自动修复未完成，') +
                '仍未取得确认。' + (reason ? reason : '');
        }

        function updateParsedSourceReviewState(index) {
            const q = parsedQuestionsData[index];
            const card = document.getElementById(`parsed-card-${index}`);
            if (!q || !card || card.__sourceQuestion !== q || !parsedQuestionHasSourceReview(q)) return;
            const display = parsedSourceReviewDisplay(index, q);
            const label = card.querySelector('.card-source-review-status');
            if (label) label.textContent = display.label;
            const panel = card.querySelector('.card-source-review-panel');
            if (panel) panel.dataset.reviewState = display.state;
            const explanation = card.querySelector('.card-source-review-explanation');
            if (explanation) explanation.textContent = display.explanation;
            const reasons = card.querySelector('.card-source-review-reasons');
            if (reasons) reasons.textContent = display.reasons.map(parsedSourceReasonText).join('\n');
            const repair = card.querySelector('.card-source-review-repair');
            if (repair) repair.textContent = display.state === 'edited' ? '' : parsedSourceRepairSummary(q);
            updateParsedFormulaNotice(card, q, display);
        }

        function updateParsedFormulaNotice(card, q, display) {
            let notice = card.querySelector('.card-formula-review-notice');
            const review = q.source_review || {};
            const native = Array.isArray(review.native_extraction_risks) && review.native_extraction_risks.some(item =>
                item.native_missing_glyphs === true || ['native_missing_glyphs', 'mtef_unavailable', 'symbols_unavailable']
                    .some(key => Number(item.risk_counters?.[key]) > 0));
            const confirmed = display.state === 'confirmed';
            const meaningful = !confirmed && display.state !== 'edited' && (review.formula_notice_required === true || native ||
                (display.state === 'different' && display.reasons.some(reason => /公式|符号|字母|上下标/.test(reason))));
            if (!notice && meaningful) {
                notice = document.createElement('p');
                notice.className = 'card-formula-review-notice mb-1 text-[11px] leading-5 text-amber-700 dark:text-amber-300';
                const preview = card.querySelector('.card-content-preview');
                if (preview) preview.parentElement.insertBefore(notice, preview);
                else card.prepend(notice);
            }
            if (notice) {
                notice.hidden = !meaningful;
                notice.textContent = meaningful ? '公式待复核：有具体提取疑点，请对照原文查看。' : '';
            }
        }

        function invalidateParsedSourceReview(index) {
            const q = parsedQuestionsData[index];
            if (!q) return;
            parsedFigureReviewEdits.add(q);
            if (!parsedQuestionHasSourceReview(q)) {
                if (parsedFigureReviewReport) renderPdfFigureReviewPanel(parsedFigureReviewReport);
                return;
            }
            if (parsedQuestionWasVisionVerified(q)) parsedSourceVisionVerifications.set(q, null);
            parsedSourceReviewSnapshots.set(q, null);
            updateParsedSourceReviewState(index);
            if (parsedSourceReviewReport) renderSourceIntegrityReport(parsedSourceReviewReport);
            updateSelectedCount();
        }

        function createSourceExcerptDetails(excerpt, title = '展开原文对照') {
            const details = document.createElement('details');
            details.className = 'mt-2';
            const summary = document.createElement('summary');
            summary.className = 'cursor-pointer font-semibold py-2';
            summary.textContent = title;
            const source = document.createElement('div');
            source.className = 'whitespace-pre-wrap break-words max-h-72 overflow-y-auto rounded-lg border border-amber-200 bg-white p-3 text-slate-800 font-mono text-xs';
            // Raw source may contain HTML or model text. Preserve it as text,
            // and let KaTeX render only explicit math with trust disabled.
            source.textContent = String(excerpt || '未取得对应原文，请打开原始文件核对。');
            details.appendChild(summary);
            details.appendChild(source);
            const sourceImages = new Set();
            const imagePattern = /!\[[^\]\n]*\]\(\s*(\/static\/(?:uploads|test_uploads)\/[^\s)]+)\s*\)/g;
            let imageMatch;
            while ((imageMatch = imagePattern.exec(String(excerpt || ''))) !== null) {
                const safePath = window.MathBankSafe.safeImageUrl(imageMatch[1]);
                if (safePath) sourceImages.add(safePath);
            }
            if (sourceImages.size) {
                const images = document.createElement('div');
                images.className = 'mt-2 flex flex-wrap gap-2';
                sourceImages.forEach(path => {
                    const img = document.createElement('img');
                    img.src = path;
                    img.alt = '原文插图，仅供对照';
                    img.loading = 'lazy';
                    img.decoding = 'async';
                    img.className = 'max-w-full max-h-56 object-contain rounded-lg border border-amber-200 bg-white cursor-zoom-in';
                    img.dataset.safeImageOpen = 'true';
                    img.title = '点击查看原图';
                    images.appendChild(img);
                });
                details.appendChild(images);
            }
            details.addEventListener('toggle', () => {
                if (!details.open || details.dataset.mathRendered) return;
                if (typeof renderMathInElement === 'function') {
                    renderMathInElement(source, {
                        delimiters: [
                            {left: '$$', right: '$$', display: true},
                            {left: '$', right: '$', display: false},
                            {left: '\\(', right: '\\)', display: false},
                            {left: '\\[', right: '\\]', display: true}
                        ],
                        throwOnError: false,
                        trust: false
                    });
                    details.dataset.mathRendered = 'true';
                }
            });
            return details;
        }

        function parsedClassificationValues(card, q) {
            const value = (selector, field) => String(card?.querySelector(selector)?.value ?? q?.[field] ?? '');
            return {
                category_compulsory: value('.card-compulsory', 'category_compulsory'),
                category_chapter: value('.card-chapter', 'category_chapter'),
                category_knowledge: value('.card-knowledge', 'category_knowledge')
            };
        }

        function parsedClassificationCatalog() {
            return typeof categoryTree !== 'undefined' ? categoryTree : (window.categoryTree || {});
        }

        function parsedClassificationCatalogSignature() {
            const tree = parsedClassificationCatalog();
            if (!tree || !Object.keys(tree).length) return '';
            const serialized = JSON.stringify([window.activeCurriculumVersion || '', tree]);
            let hash = 2166136261;
            for (let i = 0; i < serialized.length; i++) {
                hash = Math.imul(hash ^ serialized.charCodeAt(i), 16777619);
            }
            return String(hash >>> 0);
        }

        function parsedClassificationProblem(values) {
            const tree = parsedClassificationCatalog();
            const own = (object, key) => object && Object.prototype.hasOwnProperty.call(object, key);
            if (!tree || !Object.keys(tree).length) return 'catalog_pending';
            const compulsory = values.category_compulsory;
            const chapter = values.category_chapter;
            const knowledge = values.category_knowledge;
            if (!compulsory || !own(tree, compulsory)) return 'compulsory';
            if (!chapter || !own(tree[compulsory], chapter)) return 'chapter';
            if (knowledge && (!Array.isArray(tree[compulsory][chapter])
                    || !tree[compulsory][chapter].includes(knowledge))) return 'knowledge';
            return '';
        }

        function parsedQuestionNeedsClassificationReview(index, q = parsedQuestionsData[index]) {
            const review = q?.classification_review;
            if (!review || typeof review !== 'object') return false;
            const previousState = JSON.stringify([review.required, review.catalog_signature, review.catalog_changed]);
            const card = document.getElementById(`parsed-card-${index}`);
            const values = parsedClassificationValues(card?.__sourceQuestion === q ? card : null, q);
            const signature = parsedClassificationCatalogSignature();
            const problem = parsedClassificationProblem(values);
            if (signature && review.catalog_signature && review.catalog_signature !== signature) {
                review.required = true;
                review.catalog_changed = true;
            }
            if (signature && !review.catalog_signature) review.catalog_signature = signature;
            if (problem && problem !== 'catalog_pending') review.required = true;
            if (problem !== 'catalog_pending' && review.confirmed_by === 'user' && review.confirmed_classification
                    && JSON.stringify(review.confirmed_classification) !== JSON.stringify(values)) {
                review.required = true;
            }
            if (previousState !== JSON.stringify([review.required, review.catalog_signature, review.catalog_changed])) {
                window.MathBankDocumentImportSession?.saveSoon();
            }
            return review.required === true || problem === 'catalog_pending';
        }

        function confirmParsedClassificationReview(index) {
            const q = parsedQuestionsData[index];
            const card = document.getElementById(`parsed-card-${index}`);
            if (!q?.classification_review || !card || card.__sourceQuestion !== q) return false;
            const values = parsedClassificationValues(card, q);
            if (parsedClassificationProblem(values)) {
                updateParsedClassificationReview(index);
                return false;
            }
            Object.assign(q, values);
            Object.assign(q.classification_review, {
                required: false, confirmed_by: 'user', confirmed_classification: {...values},
                catalog_signature: parsedClassificationCatalogSignature(), catalog_changed: false
            });
            const checkbox = card.querySelector('.card-select-checkbox');
            if (checkbox && !q.saved) checkbox.checked = true;
            updateParsedClassificationReview(index);
            updateParsedSavedState(index);
            updateSelectedCount();
            window.MathBankDocumentImportSession?.saveSoon();
            return true;
        }

        function updateParsedClassificationReview(index) {
            const q = parsedQuestionsData[index];
            const card = document.getElementById(`parsed-card-${index}`);
            const review = q?.classification_review;
            if (!review || !card || card.__sourceQuestion !== q) return;
            const required = parsedQuestionNeedsClassificationReview(index, q);
            let panel = card.querySelector('.card-classification-review');
            const wasRequired = panel?.dataset.classificationRequired === 'true';
            if (required && (!panel || !wasRequired) && !q.saved) {
                const checkbox = card.querySelector('.card-select-checkbox');
                if (checkbox) checkbox.checked = false;
            }
            if (!panel) {
                panel = document.createElement('div');
                panel.className = 'card-classification-review rounded-lg px-3 py-2 text-[10px]';
                const status = document.createElement('p');
                status.className = 'card-classification-status font-semibold';
                panel.appendChild(status);
                const message = document.createElement('p');
                message.className = 'card-classification-message mt-1 whitespace-pre-wrap break-words';
                panel.appendChild(message);
                const details = document.createElement('details');
                details.className = 'mt-1';
                const summary = document.createElement('summary');
                summary.className = 'cursor-pointer';
                summary.textContent = '查看原分类建议';
                details.appendChild(summary);
                const original = document.createElement('p');
                original.className = 'card-classification-original mt-1 whitespace-pre-wrap break-words';
                const labels = {category_compulsory: '学段', category_chapter: '章节', category_knowledge: '小节'};
                original.textContent = Object.entries(labels).map(([field, label]) =>
                    `${label}：${String(review.original?.[field] || '（未提供）')}`).join('\n');
                if (review.candidates) original.textContent += '\n目录候选：' + JSON.stringify(review.candidates);
                details.appendChild(original);
                panel.appendChild(details);
                const confirm = document.createElement('button');
                confirm.type = 'button';
                confirm.className = 'card-classification-confirm glass-btn mt-2 px-3 py-1.5 rounded-lg font-semibold';
                confirm.textContent = '按整章保留';
                confirm.addEventListener('click', () => {
                    if (parsedClassificationProblem(parsedClassificationValues(card, q)) === 'knowledge') {
                        card.querySelector('.card-knowledge').value = '';
                    }
                    confirmParsedClassificationReview(index);
                });
                panel.appendChild(confirm);
                const linkage = card.querySelector('.card-compulsory')?.parentElement;
                if (linkage) card.insertBefore(panel, linkage.nextSibling);
                else card.prepend(panel);
            }
            panel.dataset.classificationRequired = String(required);
            panel.className = 'card-classification-review rounded-lg px-3 py-2 text-[10px] ' +
                (required ? 'border border-amber-200 bg-amber-50 text-amber-800' : 'text-slate-500');
            panel.querySelector('.card-classification-status').textContent = required ? '分类待确认'
                : (review.confirmed_by === 'user' ? '分类已人工确认' : '分类名称已匹配当前目录');
            const values = parsedClassificationValues(card, q);
            const problem = parsedClassificationProblem(values);
            const message = panel.querySelector('.card-classification-message');
            message.hidden = !required;
            message.textContent = problem === 'catalog_pending' ? '教材目录尚未加载，请稍后确认分类。'
                : review.catalog_changed ? '教材目录已变化，请重新选择或确认当前分类。'
                : (String(review.message || '') || '原分类无法唯一匹配当前目录，请选择学段和章节后导入。');
            const confirm = panel.querySelector('.card-classification-confirm');
            confirm.hidden = !required || Boolean(problem && problem !== 'knowledge');
            confirm.textContent = !problem && values.category_knowledge ? '确认当前分类' : '按整章保留';
        }

        function refreshParsedClassificationReviews() {
            const signature = parsedClassificationCatalogSignature();
            parsedQuestionsData.forEach((q, index) => {
                if (!q?.classification_review) return;
                const card = document.getElementById(`parsed-card-${index}`);
                if (card?.__sourceQuestion === q && signature && card.__classificationOptionsSignature !== signature) {
                    card.__refreshClassificationOptions?.();
                }
                updateParsedClassificationReview(index);
            });
        }
        window.refreshParsedClassificationReviews = refreshParsedClassificationReviews;

        function parsedSourceReasonText(reason) {
            const labels = {
                source_math_delimiter_requires_review: '原识图稿的公式定界符需核对，请对照原页检查该题公式。',
                source_structure_census_requires_review: '题目数量或边界尚未完成独立核对，请检查逐页识图稿。',
                fragment_math_review: '本题首次识图稿的公式格式需要对照原页核对。',
                fragment_choices_review: '本题首次识图稿的选项或公式结构需要核对。',
                control_characters: '本题识图稿含异常字符，原稿已保留，请对照原页修改。',
                figure_layout_review: '本题的配图位置尚需核对，原图位已保留。',
                fragment_incoming_edge_ignored_for_visible_head: '已按清晰原题号独立保留本题；模型的跨页标记有冲突，请核对。',
                original_answer_conflict: '发现同一题号的多份原答案，已保留原文供核对。',
                fragment_answer_boundary_recovered: '已按原题号在本地分开相邻答案，原文未改，请核对归属。',
                fragment_same_page_continuation: '已合并本页相邻的同题续文，请对照原页核对。',
                fragment_answer_outgoing_recovered: '已按相邻原题号与原页范围连接跨页原答案，请对照原页核对。',
                fragment_answer_same_page_edge_recovered: '已按连续原文连接本题答案尾段，原模型的续页标记仍需核对。',
                fragment_answer_same_page_tail_recovered: '已按同页前后连续题号接回答案尾段，原文未改，请核对。',
                fragment_answer_outgoing_ignored_for_same_page_head: '已按同页下一题号纠正错误续页关系，原文未改，请核对。',
                fragment_possible_answer_tail_unassigned: '原页还有可能属于本题的答案尾段，已保留待核对，尚未自动合并。',
                fragment_continuation_unclosed: '跨页标记未能完整对应，已保留能确认的本题内容，请对照原页核对。',
                fragment_outgoing_not_page_tail: '续页标记与本页顺序不符，已保留本题原文，请核对是否完整。'
            };
            return labels[reason] || String(reason || '');
        }

        function renderParsedSourceReview(card, q, index) {
            if (!parsedQuestionHasSourceReview(q)) return;
            const panel = document.createElement('details');
            panel.className = 'card-source-review-panel text-[10px] text-slate-500';
            const status = document.createElement('summary');
            status.className = 'card-source-review-status cursor-pointer py-1';
            panel.appendChild(status);
            const explanation = document.createElement('p');
            explanation.className = 'card-source-review-explanation mt-2';
            panel.appendChild(explanation);
            const reasons = document.createElement('div');
            reasons.className = 'card-source-review-reasons mt-1 whitespace-pre-wrap';
            reasons.textContent = (Array.isArray(q.source_review.reasons) ? q.source_review.reasons : [])
                .map(parsedSourceReasonText).join('\n');
            panel.appendChild(reasons);
            const repair = document.createElement('p');
            repair.className = 'card-source-review-repair mt-1 whitespace-pre-wrap break-words';
            panel.appendChild(repair);
            const sourceDetails = createSourceExcerptDetails(q.source_review.source_excerpt, '查看原文依据');
            const attempt = parsedQuestionWasVisionVerified(q)
                ? q.source_review.verification : q.source_review.verification_attempt;
            if (typeof attempt?.evidence === 'string') {
                const evidence = document.createElement('p');
                evidence.className = 'mt-2 whitespace-pre-wrap break-words';
                evidence.textContent = '模型核验记录：' + attempt.evidence;
                sourceDetails.insertBefore(evidence, sourceDetails.children[1] || null);
            }
            panel.appendChild(sourceDetails);
            const history = document.createElement('details');
            history.className = 'card-source-review-history mt-2';
            const historyTitle = document.createElement('summary');
            historyTitle.className = 'cursor-pointer py-1';
            historyTitle.textContent = '查看最初提取说明';
            history.appendChild(historyTitle);
            const historyText = document.createElement('p');
            historyText.className = 'whitespace-pre-wrap break-words';
            historyText.textContent = (Array.isArray(q.source_review.reasons) ? q.source_review.reasons
                .filter(reason => typeof reason === 'string') : []).map(parsedSourceReasonText).join('\n');
            history.appendChild(historyText);
            panel.appendChild(history);
            const repairHistory = Array.isArray(q.source_review.repair?.history) ? q.source_review.repair.history : [];
            if (repairHistory.length) {
                const audit = document.createElement('details');
                audit.className = 'card-source-review-repair-history mt-2';
                const auditTitle = document.createElement('summary');
                auditTitle.className = 'cursor-pointer py-1';
                auditTitle.textContent = '查看自动修复记录';
                audit.appendChild(auditTitle);
                const auditText = document.createElement('div');
                auditText.className = 'whitespace-pre-wrap break-words max-h-72 overflow-y-auto';
                const entries = repairHistory.slice(0, 5).map((entry, round) => {
                    const decision = {equivalent: '核验通过', different: '仍有差异', uncertain: '无法确认', not_checked: '未完成核验'}[entry?.decision] || '未完成核验';
                    const patches = Array.isArray(entry?.patches) ? entry.patches.slice(0, 8).filter(patch =>
                        ['content', 'answer_markdown'].includes(patch?.field) && typeof patch.before === 'string' && typeof patch.after === 'string') : [];
                    return `第 ${round + 1} 轮：${decision}` +
                        (typeof entry?.verification_evidence === 'string' ? `\n复核依据：${entry.verification_evidence}` : '') +
                        patches.map(patch => `\n${patch.field === 'content' ? '题干' : '答案'}修正前：${patch.before}\n修正稿：${patch.after}`).join('');
                });
                auditText.textContent = '以下记录导入阶段的修正过程；未通过复核的修正稿不会替换题文。\n\n' + entries.join('\n\n');
                audit.appendChild(auditText);
                panel.appendChild(audit);
            }
            card.insertBefore(panel, card.lastElementChild || null);
            updateParsedSourceReviewState(index);
        }

        function pdfReportReusesSplit(report) {
            return (report?.pdf_project_legacy_parse || report?.pdf_project_parse)?.reused === true
                || report?.pdf_resume?.reused_split === true;
        }

        function pdfFigureReviewItems(report) {
            const items = report?.pdf_figure_review?.items;
            if (!Array.isArray(items)) return [];
            const seen = new Set();
            return items.filter(item => {
                if (!item || !Number.isSafeInteger(item.page_number) || item.page_number < 1
                        || typeof item.slot_id !== 'string' || !item.slot_id.trim()) return false;
                const key = JSON.stringify([item.page_number, item.slot_id]);
                if (seen.has(key)) return false;
                seen.add(key);
                return true;
            });
        }

        function pdfFigureReviewReason(value) {
            const messages = {
                not_reviewed: '等待自动配图核验。',
                provider_unavailable: '配图核验服务未配置或当前不可用，可手动补图。',
                unknown_request_outcome: '上次配图请求的响应尚未确定，不会自动重复请求。',
                budget_limit: '本轮自动配图核验额度已用完，未通过的图保留待补。',
                crop_not_accepted: '原配图尚未通过核验，请对照原页补图。',
                recrop_not_accepted: '重新裁切的配图仍未通过核验，请对照原页补图。',
                anchor_unresolved: '配图无法唯一对应到正文位置，请选择题卡后手动补图。',
                reviewed_asset_changed: '已核验的缓存图片发生变化，需要重新核对或手动补图。',
                candidate_overlaps_neighbor: '新图框与其他图或正文重叠，已保留待补。',
                initial_overlaps_neighbor: '原图框与其他图或正文重叠，已保留待补。',
                relocation_uncertain: '尚不能确定完整图框，请对照原页手动截图。'
            };
            const code = typeof value === 'string' ? value.trim() : '';
            if (Object.prototype.hasOwnProperty.call(messages, code)) return {message: messages[code], code};
            const requestFailure = /^(?:http(?:_error|_[1-5]\d\d)|(?:invalid|malformed|incomplete)_(?:json|response|protocol)|(?:request|response|protocol|transport)_(?:failed|error|invalid|incomplete)|cached_failed_request|[A-Z][A-Za-z]{0,63}(?:Error|Exception)|(?:Read|Connect)?Timeout)$/;
            return requestFailure.test(code)
                ? {message: '配图核验请求或回复未能完成检查，配图保留待补。', code}
                : {message: '配图尚未完成核验，请对照原页补图。', code: ''};
        }

        function pdfFigureReviewSummary(report) {
            const review = report?.pdf_figure_review;
            if (!review || typeof review !== 'object') return '';
            const known = value => Number.isSafeInteger(value) && value >= 0;
            const total = known(review.total) ? review.total : null;
            const verified = known(review.verified) && total !== null && review.verified <= total ? review.verified : null;
            const labels = [verified === null ? '配图通过进度暂未提供' : `配图通过 ${verified}/${total}`];
            if (known(review.corrected)) labels.push(`重裁 ${review.corrected}`);
            labels.push(known(review.pending) ? `待补 ${review.pending}` : '待补数量暂未提供');
            if (known(review.checked) && total !== null && review.checked <= total) {
                labels.push(`已取得核验结论 ${review.checked}/${total}`);
            }
            if (known(review.reused) && review.reused > 0) labels.push(`复用 ${review.reused} 幅核验记录`);
            if (known(review.calls)) labels.push(`本次配图模型调用 ${review.calls} 次`);
            if (review.status === 'disabled') labels.push('本次未启用自动配图核验');
            return labels.join(' · ');
        }

        function pdfFigureReviewPageIndex(pageNumber) {
            if (!Number.isSafeInteger(pageNumber) || pageNumber < 1) return -1;
            const matches = (Array.isArray(window.pdfPageImages) ? window.pdfPageImages : [])
                .map((_url, index) => originalPdfPageNumber(index) === pageNumber ? index : -1)
                .filter(index => index >= 0);
            return matches.length === 1 ? matches[0] : -1;
        }

        function pdfFigureReviewQuestionIndex(item) {
            if (Number.isSafeInteger(item.source_number) && item.source_number > 0) {
                const matches = parsedQuestionsData.map((question, index) =>
                    question?.source_number === item.source_number ? index : -1).filter(index => index >= 0);
                return matches.length === 1 ? matches[0] : -1;
            }
            const index = item.question_index;
            return Number.isSafeInteger(index) && index >= 0 && index < parsedQuestionsData.length ? index : -1;
        }

        function renderPdfFigureReviewPanel(report) {
            parsedFigureReviewReport = report;
            let panel = document.getElementById('pdfFigureReviewPanel');
            const summary = pdfFigureReviewSummary(report);
            if (!summary) {
                if (panel) panel.remove();
                return;
            }
            const wrapper = document.getElementById('parsedQuestionsWrapper');
            if (!wrapper) return;
            if (!panel) {
                panel = document.createElement('section');
                panel.id = 'pdfFigureReviewPanel';
                panel.className = 'rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-slate-700 shrink-0 space-y-2';
                const heading = document.createElement('strong');
                heading.textContent = '自动配图核验记录';
                panel.appendChild(heading);
                for (const name of ['receipt', 'summary', 'edited']) {
                    const line = document.createElement('p');
                    line.className = `pdf-figure-review-${name} whitespace-pre-wrap break-words`;
                    if (name === 'summary') line.ariaLive = 'polite';
                    panel.appendChild(line);
                }
                const list = document.createElement('div');
                list.className = 'pdf-figure-review-items space-y-2';
                panel.appendChild(list);
                const note = document.createElement('p');
                note.className = 'text-[11px] text-slate-600';
                note.textContent = '可先导入题文；待补图可对照原页后手动截图，不需要逐题确认。';
                panel.appendChild(note);
                wrapper.insertBefore(panel, wrapper.firstChild);
            }
            const receipt = panel.querySelector('.pdf-figure-review-receipt');
            receipt.textContent = report?.pdf_local_draft?.persisted === true ? '首次正文稿已保存。' : '';
            receipt.hidden = !receipt.textContent;
            panel.querySelector('.pdf-figure-review-summary').textContent = summary;
            const edited = parsedQuestionsData.some(question => parsedFigureReviewEdits.has(question)
                || parsedSourceReviewSnapshots.has(question) && parsedSourceReviewSnapshots.get(question) === null);
            const changed = panel.querySelector('.pdf-figure-review-edited');
            changed.hidden = !edited;
            changed.textContent = edited ? '后续已手动调整，以当前题卡为准；以上保留自动核验时的记录。' : '';
            const pending = pdfFigureReviewItems(report).filter(item => !['verified', 'corrected'].includes(item.status));
            const signature = JSON.stringify([pending, window.pdfPageImages, window.pdfPageNumbers,
                parsedQuestionsData.map(question => [question.project_card_id || '', question.source_number || null])]);
            const list = panel.querySelector('.pdf-figure-review-items');
            if (list.dataset.signature === signature) return;
            list.dataset.signature = signature;
            list.innerHTML = '';
            pending.forEach(item => {
                const row = document.createElement('div');
                row.className = 'pdf-figure-review-item rounded-lg border border-amber-200 bg-white p-2 space-y-2';
                row.dataset.pageNumber = String(item.page_number);
                row.dataset.slotId = item.slot_id;
                const reason = document.createElement('p');
                reason.className = 'pdf-figure-review-reason whitespace-pre-wrap break-words';
                const explanation = pdfFigureReviewReason(item.reason);
                reason.textContent = `原卷第 ${item.page_number} 页 · ${item.slot_id}：` + explanation.message;
                if (explanation.code) reason.title = '原因代码：' + explanation.code;
                row.appendChild(reason);
                const actions = document.createElement('div');
                actions.className = 'flex flex-wrap items-center gap-2';
                const pageIndex = pdfFigureReviewPageIndex(item.page_number);
                const url = pageIndex >= 0 ? window.MathBankSafe.safeImageUrl(window.pdfPageImages[pageIndex]) : '';
                if (url) {
                    const original = document.createElement('a');
                    original.className = 'font-semibold text-brand-700 underline underline-offset-2';
                    original.textContent = '查看原页';
                    original.href = url;
                    original.target = '_blank';
                    original.rel = 'noopener noreferrer';
                    actions.appendChild(original);
                }
                let questionIndex = pdfFigureReviewQuestionIndex(item);
                const selectedQuestions = parsedQuestionsData.slice();
                const generation = parsedQuestionsGeneration;
                if (questionIndex < 0 && selectedQuestions.length) {
                    const select = document.createElement('select');
                    select.className = 'pdf-figure-review-question glass-input rounded-lg px-2 py-1 text-xs max-w-full';
                    select.ariaLabel = `原卷第 ${item.page_number} 页待补图对应题卡`;
                    const placeholder = document.createElement('option');
                    placeholder.value = '';
                    placeholder.textContent = '选择需要补图的题卡';
                    select.appendChild(placeholder);
                    selectedQuestions.forEach((question, index) => {
                        const option = document.createElement('option');
                        option.value = String(index);
                        option.textContent = Number.isSafeInteger(question.source_number) && question.source_number > 0
                            ? `原题号 ${question.source_number}` : `第 ${index + 1} 张题卡`;
                        select.appendChild(option);
                    });
                    select.addEventListener('change', () => {
                        const value = select.value === '' ? -1 : Number(select.value);
                        questionIndex = Number.isSafeInteger(value) && value >= 0 && value < selectedQuestions.length ? value : -1;
                        crop.disabled = !url || questionIndex < 0;
                    });
                    actions.appendChild(select);
                }
                const crop = document.createElement('button');
                crop.type = 'button';
                crop.className = 'pdf-figure-review-crop glass-btn px-3 py-1.5 rounded-lg text-xs font-semibold text-amber-800';
                crop.textContent = '手动截图';
                crop.disabled = !url || questionIndex < 0;
                crop.addEventListener('click', () => {
                    if (generation !== parsedQuestionsGeneration || questionIndex < 0
                            || parsedQuestionsData[questionIndex] !== selectedQuestions[questionIndex]) return;
                    openPdfCropModalForQuestion(questionIndex, {pageNumber: item.page_number, slotId: item.slot_id,
                        ...(['content', 'answer_markdown'].includes(item.target_field) ? {targetField: item.target_field} : {}),
                        ...(typeof item.slot_label === 'string' ? {slotLabel: item.slot_label} : {})});
                });
                actions.appendChild(crop);
                if (!url) {
                    const unavailable = document.createElement('span');
                    unavailable.textContent = '原页尚未载入，可重新打开工程后补图。';
                    actions.appendChild(unavailable);
                }
                row.appendChild(actions);
                list.appendChild(row);
            });
        }

        function callLedgerSummary(ledgerSource) {
            const source = ledgerSource && typeof ledgerSource === 'object' ? ledgerSource : null;
            const ledger = source
                ? (source.ledger_summary || source.call_ledger || (source.diagnostics && typeof source.diagnostics === 'object' ? source.diagnostics.ledger_summary : null))
                : null;
            if (!ledger || typeof ledger !== 'object') return '';
            const calls = Number(ledger.calls);
            if (!Number.isSafeInteger(calls) || calls < 0) return '';
            const usage = (ledger.usage && typeof ledger.usage === 'object') ? ledger.usage : {};
            const prompt = Number.isSafeInteger(usage.prompt_tokens) && usage.prompt_tokens >= 0 ? usage.prompt_tokens : null;
            const completion = Number.isSafeInteger(usage.completion_tokens) && usage.completion_tokens >= 0 ? usage.completion_tokens : null;
            const failed = Number.isSafeInteger(ledger.failed_calls) && ledger.failed_calls > 0 ? ledger.failed_calls : 0;
            const tokenPart = (prompt !== null || completion !== null)
                ? `，已知 token：输入 ${prompt === null ? 0 : prompt} / 输出 ${completion === null ? 0 : completion}` : '';
            return `本次任务模型调用 ${calls} 次${failed ? `（失败 ${failed} 次）` : ''}${tokenPart}。`;
        }

        function pdfLayoutReportSummary(layout, report) {
            if (!layout || typeof layout !== 'object') return '';
            const count = key => {
                const value = Number(layout[key]);
                return Number.isFinite(value) && value > 0 ? Math.floor(value) : 0;
            };
            const calls = Object.prototype.hasOwnProperty.call(layout, 'joint_visual_calls')
                ? `联合识图 ${count('joint_visual_calls')} 次，单独配图定位 ${count('visual_calls')} 次`
                : `配图定位调用 ${count('visual_calls')} 次`;
            const prefix = pdfReportReusesSplit(report) || report?.pdf_resume?.reused_layout === true
                ? '此前图文核对记录：' : 'PDF 图文核对：';
            return prefix + `本地图框检查 ${count('pages_checked')} 页，提取 ${count('figures_extracted')} 张配图，` +
                `已归位 ${count('figures_attached')} 张，未归位 ${count('unmatched_figures')} 张；` +
                calls +
                '本地检查与归位不代表已通过视觉核验。' +
                (count('review_pages') ? `，${count('review_pages')} 页保留配图说明。` : '。');
        }

        function pdfCurrentOcrReportSummary(vision, resume, report) {
            if (report?.pdf_draft_restore?.working_copy === true) return '本次新增识图 0 次。';
            if (!resume || typeof resume !== 'object') return '';
            const known = value => Number.isSafeInteger(value) && value >= 0;
            const reuse = known(resume.reused_visual_pages) && resume.reused_visual_pages > 0
                ? `复用 ${resume.reused_visual_pages} 页识图缓存；` : '';
            const attempts = Array.isArray(vision?.attempts) ? vision.attempts : null;
            if (!known(resume.run) || !attempts || attempts.some(item => !item || !known(item.run))) {
                return reuse || vision ? reuse + '本次新增识图次数暂未提供。' : '';
            }
            const current = attempts.filter(item => item.run === resume.run && item.http_started !== false);
            const retries = current.every(item => Number.isSafeInteger(item.attempt) && item.attempt > 0)
                ? current.filter(item => item.attempt > 1).length : null;
            return reuse + `本次新增识图 ${current.length} 次` +
                (retries ? `，其中失败后重试 ${retries} 次` : '') + '。';
        }

        function pdfExtractionReportSummary(extraction, vision, resume, report) {
            if (report?.pdf_draft_restore?.working_copy === true) {
                return '已恢复本地校对稿；本次新增识图 0 次，未调用模型。';
            }
            if (!extraction || typeof extraction !== 'object') return '';
            const count = key => {
                const value = Number(extraction[key]);
                return Number.isFinite(value) && value > 0 ? Math.floor(value) : 0;
            };
            const nativePages = count('native_pages');
            const repairedPages = Number.isSafeInteger(extraction.repaired_pages) && extraction.repaired_pages > 0
                && extraction.repaired_pages <= nativePages ? extraction.repaired_pages : 0;
            const visionCalls = Number.isSafeInteger(vision?.calls) && vision.calls > 0 ? vision.calls : 0;
            const retryCount = Number.isSafeInteger(vision?.retries) && vision.retries >= 0
                && vision.retries < visionCalls ? vision.retries : null;
            const requestSummary = resume ? pdfCurrentOcrReportSummary(vision, resume, report) : visionCalls
                ? `逐页识别请求 ${visionCalls} 次` + (retryCount !== null ? `，其中失败后重试 ${retryCount} 次` : '') +
                    (Number.isSafeInteger(vision?.timeout_seconds) && vision.timeout_seconds > 0 && vision.timeout_seconds <= 7200
                        ? `；每次超时设为 ${vision.timeout_seconds} 秒。` : '。')
                : '';
            return `PDF 提取方式：原生直提 ${nativePages} 页` +
                (repairedPages ? `（其中本地公式结构修复 ${repairedPages} 页）` : '') +
                `，局部识别 ${count('regional_pages')} 页，` +
                `整页识别 ${count('full_vision_pages')} 页。` +
                (count('native_characters_reused') ? `局部页保留原生文字 ${count('native_characters_reused')} 字符。` : '') + requestSummary;
        }

        function pdfLayoutWarnings(report) {
            // New reports retain low-level diagnostics for audit only; their
            // review items and source excerpts supply the user-facing reasons.
            if (Array.isArray(report?.pdf_review_items)) return [];
            return Array.isArray(report?.pdf_layout?.warnings)
                ? report.pdf_layout.warnings.map(value => String(value)).filter(Boolean) : [];
        }

        function pdfProjectParseReportSummary(report, options = {}) {
            if (report?.pdf_draft_restore?.working_copy === true) {
                return (options.includeOcr !== false ? '本次新增识图 0 次。 ' : '')
                    + '已恢复本地校对稿；本次新增分类请求 0 次，本次新增拆题请求 0 次，未调用模型。';
            }
            const cache = report?.pdf_project_legacy_parse || report?.pdf_project_parse;
            const parallel = report?.pdf_parallel_split;
            const draft = report?.pdf_local_draft;
            const metadata = report?.pdf_draft_metadata;
            const summaries = [];
            const known = value => Number.isSafeInteger(value) && value >= 0;
            const projectPath = draft || metadata || cache && typeof cache === 'object'
                || ['mathbank.pdf-parallel-split.v1', 'mathbank.pdf-full-context-split.v1'].includes(parallel?.schema);
            if (projectPath && options.includeOcr !== false) {
                const ocr = pdfCurrentOcrReportSummary(report?.pdf_vision, report?.pdf_resume, report);
                if (ocr) summaries.push(ocr);
            }
            if (draft || metadata) {
                if (draft) {
                    if (options.includeLocalMessage !== false) summaries.push(draft.question_count === 0
                        ? '首次识图稿已保存，逐页工作稿可继续校对。' : '首次识图稿已保存，本地题稿可直接校对入库。');
                    if (known(draft.question_count)) summaries.push(`已在本地整理 ${draft.question_count} 道题。`);
                }
                if (metadata && typeof metadata === 'object') {
                    const outerReused = cache?.reused === true;
                    const calls = outerReused ? 0 : known(metadata.new_calls) ? metadata.new_calls : (known(metadata.calls) ? metadata.calls : null);
                    const reused = outerReused || metadata.status === 'reused' || metadata.reused === true || calls === 0
                        && ((Array.isArray(metadata.reused_cards) && metadata.reused_cards.length > 0) || Number(metadata.replayed_responses) > 0);
                    if (reused) summaries.push('已复用分类结果；本次新增分类请求 0 次。');
                    else if (calls !== null) summaries.push(`本次新增分类请求 ${calls} 次。`);
                    else summaries.push('本次新增分类请求次数暂未提供。');
                    if (metadata.status === 'unconfigured') summaries.push('分类服务未配置，可手动选择分类后入库。');
                    else if (metadata.metadata_failed === true || ['failed', 'metadata_failed', 'classification_pending'].includes(metadata.status)) {
                        summaries.push('自动分类有未完成记录，可手动选择分类；已补选的以当前题卡为准。');
                    }
                }
                return summaries.join(' ');
            }
            if (cache && typeof cache === 'object') {
                const calls = known(cache.new_calls) ? cache.new_calls : (known(cache.calls) ? cache.calls : null);
                if (cache.reused === true) summaries.push('已复用拆题结果；本次新增拆题请求 0 次。');
                else if (calls !== null) summaries.push(`本次新增拆题请求 ${calls} 次。`);
                else if (cache.executor_calls === 1) summaries.push('已执行拆题，本次请求次数暂未提供。');
                if (Array.isArray(cache.cache_errors) && cache.cache_errors.length) summaries.push('缓存记录未完全保存，已有题卡与原文仍保留。');
            }
            if (parallel?.used_parallel === true && known(parallel.group_count) && parallel.group_count > 0) {
                const done = known(parallel.completed_groups) ? parallel.completed_groups : 0;
                const reused = known(parallel.reused_groups) ? parallel.reused_groups : 0;
                summaries.push(`${cache?.reused === true ? '此前题组结果' : '题组拆解'}：已完成 ${done}/${parallel.group_count} 组` +
                    (reused ? `，其中复用 ${reused} 组` : '') + '。');
                if (!cache && known(parallel.calls)) summaries.push(`本次拆题请求 ${parallel.calls} 次。`);
            }
            return summaries.join(' ');
        }

        function pdfStructureReviewState(report, task = {}) {
            const draft = report?.pdf_local_draft;
            if (draft && typeof draft === 'object') {
                const ranges = Array.isArray(draft.unresolved_ranges) ? draft.unresolved_ranges : [];
                const issues = Array.isArray(draft.page_issues) ? draft.page_issues : [];
                const reasons = Array.isArray(draft.manual_reasons) ? draft.manual_reasons : [];
                const incomplete = ['manual', 'partial'].includes(draft.status) || ranges.length > 0
                    || reasons.length > 0 || issues.some(issue => issue?.blocked === true) || draft.question_count === 0;
                const labels = {
                    duplicate_question_number: '原题号重复，需要核对题干与答案的归属',
                    missing_question_number: '原题号不完整，需要核对',
                    source_boundary_uncertain: '题目边界尚不能确定',
                    source_page_binding_unproved: '识图稿与原页的对应尚需核对',
                    question_section_missing: '尚不能确定正文题目分区',
                    question_region_unproved: '答案标题之前尚未找到可确认的题干区域，需要核对逐页稿',
                    answer_section_ambiguous: '原版答案分区不唯一，需要核对',
                    question_numbers_unproved: '原题号与题目边界尚需核对',
                    question_number_census_requires_review: '原题号范围需要核对',
                    unbalanced_environment: '公式或表格环境不匹配，需要核对逐页稿',
                    empty_question_content: '该题尚未取得完整正文，需要核对逐页稿',
                    original_answer_ambiguous: '原版答案不能唯一对应，需要核对',
                    original_answer_unassigned: '部分原版答案尚未对应到题目',
                    original_answer_without_question: '原版答案中的题号尚未找到对应原题',
                    source_structure_requires_review: '原文中的公式、选项或表格结构需要核对',
                    source_math_delimiter_requires_review: parsedSourceReasonText('source_math_delimiter_requires_review'),
                    source_structure_census_requires_review: parsedSourceReasonText('source_structure_census_requires_review'),
                    nested_table: '表格包含嵌套结构，暂不能可靠确定题目边界',
                    invalid_choice_structure: '选项结构不完整，需要核对',
                    empty_source: '未取得可用于拆题的原文',
                    no_question_starts: '未找到可可靠绑定的题号',
                    source_contains_review_marker: '原文含待核对或待补占位，需要对照原页',
                    global_source_boundary_uncertain: '题目边界尚不能确定',
                    unowned_source_text: '部分原文尚未归属到题目',
                    unowned_section_statement: '部分说明尚未确定所属题目',
                    ambiguous_answer_binding: '原版答案与题目尚不能唯一对应',
                    unclosed_environment: '公式或表格结构未闭合，需要核对逐页稿',
                    empty_choice_options: '选项列表中存在空选项，需要核对',
                    fragment_metadata_missing: '此页已保留人工工作稿，需要核对题目与答案的对应',
                    fragment_pages_pending: '此页仍在识别，已到达页面的题卡可以先校对',
                    fragment_answer_boundary_recovered: '已按原题号在本地分开相邻答案，原文未改，请核对归属',
                    fragment_same_page_continuation: '已合并本页相邻的同题续文，请对照原页核对',
                    fragment_answer_outgoing_recovered: parsedSourceReasonText('fragment_answer_outgoing_recovered'),
                    fragment_answer_same_page_edge_recovered: parsedSourceReasonText('fragment_answer_same_page_edge_recovered'),
                    fragment_answer_same_page_tail_recovered: parsedSourceReasonText('fragment_answer_same_page_tail_recovered'),
                    fragment_answer_outgoing_ignored_for_same_page_head: parsedSourceReasonText('fragment_answer_outgoing_ignored_for_same_page_head'),
                    fragment_possible_answer_tail_unassigned: parsedSourceReasonText('fragment_possible_answer_tail_unassigned'),
                    number_embedded_answer_boundary_unproved: '原答案中疑似混入下一题，相关原文已单独保留',
                    fragment_continuation_unproved: '跨页续文尚不能唯一对应，已单独保留原文',
                    fragment_continuation_unclosed: '跨页题目或答案尚未找到完整续文',
                    fragment_continuation_interrupted: '跨页关系存在冲突，相关原文已单独保留',
                    fragment_outgoing_not_page_tail: '续页标记与本页顺序不符，需要核对',
                    fragment_repeated_head_continuation_conflict: '重复题号与跨页标记冲突，需要核对',
                    fragment_question_number_gap: '原题号不连续，请核对是否存在漏题',
                    fragment_page_incomplete: '此页尚未完整识别，已保留首次识图稿',
                    page_incomplete: '此页尚未完整识别，已保留首次识图稿',
                    number_prefix_unproved: '原题号与正文开头尚不能可靠对应',
                    number_prefix_missing: '正文开头缺少可确认的原题号',
                    number_mismatch: '识别题号与正文中的题号不一致',
                    number_missing: '此段尚未识别出可靠原题号',
                    number_not_applicable: '题号标记与内容类型冲突，需要核对',
                    duplicate_stem_number: '发现重复原题号，相关题文已单独保留',
                    no_proved_stem_fragments: '暂未找到能可靠对应的题干，逐页原稿已保留',
                    stem_relationship_unproved: '题干归属尚不能确认，原文已保留',
                    unknown_role: '此段尚不能判断是题目、答案还是说明，原文已保留',
                    unknown_edge: '此段的跨页关系尚不能确认，原文已保留',
                    original_answer_conflict: parsedSourceReasonText('original_answer_conflict'),
                    fragment_math_review: parsedSourceReasonText('fragment_math_review'),
                    fragment_choices_review: parsedSourceReasonText('fragment_choices_review'),
                    control_characters: parsedSourceReasonText('control_characters'),
                    figure_layout_review: parsedSourceReasonText('figure_layout_review'),
                    fragment_incoming_edge_ignored_for_visible_head: parsedSourceReasonText('fragment_incoming_edge_ignored_for_visible_head')
                };
                const describe = item => {
                    if (!item || typeof item !== 'object') return '';
                    const pages = [...new Set((Array.isArray(item.page_numbers) ? item.page_numbers : [item.page_number])
                        .filter(number => Number.isInteger(number) && number > 0))].sort((a,b) => a-b);
                    const scope = pages.length ? `第 ${pages.join('、')} 页` : '';
                    const number = Number.isInteger(item.source_number) && item.source_number > 0 ? `原题号 ${item.source_number}` : '';
                    const reasons = Array.isArray(item.reason_codes) ? item.reason_codes : [item.reason_code || item.reason];
                    const message = typeof item.message === 'string' && item.message.trim() ? item.message.trim()
                        : [...new Set(reasons.filter(code => typeof code === 'string' && code).map(code => labels[code] || '本地整理原因：' + code))].join('；');
                    const prefix = [scope, number].filter(Boolean).join('，');
                    return (prefix ? prefix + '：' : '') + (message || '原文尚未归属，已保留逐页工作稿。');
                };
                const lines = [...new Set([...issues, ...ranges, ...reasons.map(reason =>
                    typeof reason === 'string' ? {reason} : reason)].map(describe).filter(Boolean))];
                if (incomplete && !lines.length) lines.push('部分原文尚未整理为题卡，逐页识图稿已保留，可校对后在本地重新整理。');
                return {localDraft: true, incomplete, manual: draft.status === 'manual', lines, issues,
                    classificationPending: report?.pdf_draft_metadata?.metadata_failed === true
                        || ['failed', 'metadata_failed', 'unconfigured', 'classification_pending'].includes(report?.pdf_draft_metadata?.status),
                    summary: pdfProjectParseReportSummary(report, {includeLocalMessage: false})};
            }
            // A cached parse report may coexist with the current local
            // structure check. Prefer its concrete blockers over a generic
            // legacy partial-result message.
            const localStructure = report?.pdf_local_structure || {};
            const localIssues = Array.isArray(localStructure.page_issues) ? localStructure.page_issues
                : (Array.isArray(report?.pdf_project_structure?.page_issues) ? report.pdf_project_structure.page_issues : []);
            const localReasons = Array.isArray(localStructure.manual_reasons) ? localStructure.manual_reasons : [];
            const draftBoundaryCodes = ['answer_section_ambiguous', 'question_section_missing',
                'question_region_unproved', 'source_structure_census_requires_review',
                'source_page_binding_unproved', 'question_numbers_unproved'];
            const currentDraftBlocker = localReasons.some(code => draftBoundaryCodes.includes(code))
                || localIssues.some(issue => Array.isArray(issue?.reason_codes)
                    && issue.reason_codes.some(code => draftBoundaryCodes.includes(code)));
            if (currentDraftBlocker) {
                const review = pdfStructureReviewState({...report,
                    pdf_local_draft: {status: 'manual', question_count: 0, manual_reasons: localReasons,
                        page_issues: localIssues, unresolved_ranges: []}}, task);
                return {...review, localDraft: false, summary: pdfProjectParseReportSummary(report)};
            }
            const current = report?.pdf_project_legacy_parse || report?.pdf_project_parse;
            const parallel = report?.pdf_parallel_split;
            if ((current && typeof current === 'object')
                    || ['mathbank.pdf-parallel-split.v1', 'mathbank.pdf-full-context-split.v1'].includes(parallel?.schema)) {
                const incomplete = task.partial === true || current?.partial === true
                    || ['partial', 'cancelled', 'source_changed'].includes(parallel?.status)
                    || ['partial', 'partial_manual_review'].includes(current?.status)
                    || (typeof task.partial !== 'boolean' && report?.pdf_project_partial === true);
                const lines = [];
                if (incomplete) {
                    (Array.isArray(parallel?.groups) ? parallel.groups : []).forEach(group => {
                        if (!['failed', 'pending', 'running'].includes(group?.status)) return;
                        const numbers = [...new Set((Array.isArray(group.source_numbers) ? group.source_numbers : [])
                            .filter(n => Number.isSafeInteger(n) && n > 0))].sort((a,b) => a-b);
                        if (numbers.length) lines.push(`原题号 ${numbers.join('、')} 所在题组尚未完成，原文已保留。`);
                    });
                    if (!lines.length) lines.push('部分题目或原文范围尚未处理完成，未处理的原文和已有题卡均已保留。');
                }
                return {incomplete, manual: false, lines, issues: [], summary: pdfProjectParseReportSummary(report)};
            }
            const local = report?.pdf_local_structure || {};
            const codes = Array.isArray(local.manual_reasons) ? local.manual_reasons.filter(value => typeof value === 'string') : [];
            const issues = Array.isArray(local.page_issues) ? local.page_issues
                : (Array.isArray(report?.pdf_project_structure?.page_issues) ? report.pdf_project_structure.page_issues : []);
            const labels = {
                nested_table: '表格包含嵌套结构，暂不能可靠确定题目边界',
                unclosed_environment: '表格或公式环境未闭合，需要核对识别工作稿',
                empty_choice_options: '选项列表中存在空选项，需要核对',
                invalid_choice_structure: '选项结构不完整，需要核对',
                empty_source: '未取得可用于拆题的原文',
                no_question_starts: '未找到可可靠绑定的题号'
            };
            const explain = code => labels[code] || ('结构检查原因：' + code);
            const lines = [];
            issues.forEach(issue => {
                if (!Number.isInteger(issue?.page_number) || issue.page_number < 1) return;
                const reasons = Array.isArray(issue.reason_codes) ? issue.reason_codes.filter(code => typeof code === 'string') : [];
                if (!reasons.length) return;
                const number = Number.isInteger(issue.source_number) && issue.source_number > 0 ? `，原题号 ${issue.source_number}` : '';
                lines.push(`第 ${issue.page_number} 页${number}：` + [...new Set(reasons)].map(explain).join('；'));
            });
            if (!lines.length) lines.push(...[...new Set(codes)].map(explain));
            const manual = codes.length > 0 || issues.some(issue => issue?.blocked === true)
                || ['manual_review', 'partial_manual_review'].includes(local.status);
            const incomplete = task.partial === true || report?.pdf_project_partial === true || manual;
            if (incomplete && !lines.length) lines.push('部分题目或原文范围尚未可靠归类，已有识别原文已保留。');
            return { incomplete, manual, lines, issues };
        }

        function paperSplittingReportSummary(splitting, validation) {
            const partialSummary = validation?.partial === true
                && Number.isSafeInteger(validation.accepted_count) && validation.accepted_count > 0
                && Number.isSafeInteger(validation.rejected_count) && validation.rejected_count > 0
                ? `已保留 ${validation.accepted_count} 道有效题目；另有 ${validation.rejected_count} 项题目数据不完整，未生成题卡，请对照原页检查漏题。`
                : '';
            if (!splitting || !Number.isSafeInteger(splitting.calls) || splitting.calls < 1) return partialSummary;
            const retries = Number.isSafeInteger(splitting.retries) && splitting.retries >= 0
                && splitting.retries < splitting.calls ? splitting.retries : null;
            return partialSummary + `PDF 整卷拆题请求 ${splitting.calls} 次` +
                (retries !== null ? `，其中失败后重试 ${retries} 次` : '') +
                (Number.isSafeInteger(splitting.timeout_seconds) && splitting.timeout_seconds > 0 && splitting.timeout_seconds <= 7200
                    ? `；每次超时设为 ${splitting.timeout_seconds} 秒。` : '。');
        }

        function sourceVerificationForReport(report) {
            return report?.docx_source_verification || report?.pdf_source_verification;
        }

        function pdfLayoutNotes(report) {
            const notes = Array.isArray(report?.pdf_layout?.notes)
                ? report.pdf_layout.notes.map(value => String(value)).filter(Boolean) : [];
            // The server keeps only unresolved Word extraction warnings here;
            // historical extraction counts and general diagnostics are not
            // current warnings. Keep these concrete reasons inspectable even
            // when source comparison alone preserved a source placeholder.
            if (Array.isArray(report?.word_extraction_warnings)) {
                notes.unshift(...report.word_extraction_warnings
                    .filter(value => typeof value === 'string' && value.trim())
                    .map(value => `Word 提取：${value.trim()}`));
            }
            if (Array.isArray(report?.ignored_source_notes)) {
                notes.unshift(...report.ignored_source_notes.filter(value => typeof value === 'string' && value.trim()));
            }
            const nativeQuality = Array.isArray(report?.pdf_native_quality) ? report.pdf_native_quality : [];
            nativeQuality.forEach(page => {
                if (!Number.isInteger(page?.page_number) || page.page_number <= 0 || !Array.isArray(page.reasons)) return;
                const reasons = [...new Set(page.reasons.filter(reason => typeof reason === 'string')
                    .map(reason => reason.trim()).filter(Boolean))];
                if (reasons.length) notes.push(`第${page.page_number}页转入视觉识别：${reasons.join('；')}`);
            });
            const nativeRepair = Array.isArray(report?.pdf_native_repair) ? report.pdf_native_repair : [];
            nativeRepair.forEach(page => {
                if (!Number.isSafeInteger(page?.page_number) || page.page_number <= 0
                    || !['repaired', 'fallback'].includes(page.status)) return;
                const details = Array.isArray(page.notes) ? page.notes.filter(note => typeof note === 'string')
                    .map(note => note.trim()).filter(Boolean) : [];
                if (page.status === 'fallback' && typeof page.reason === 'string' && page.reason.trim()) {
                    details.unshift(page.reason.trim());
                }
                if (details.length) notes.push(`第${page.page_number}页${page.status === 'fallback' ? '未采用' : ''}` +
                    `本地公式结构修复：${[...new Set(details)].join('；')}`);
            });
            const verification = sourceVerificationForReport(report);
            const skipped = Array.isArray(verification?.skipped_reasons) ? verification.skipped_reasons : [];
            skipped.forEach(item => {
                if (!item || typeof item.reason !== 'string' || !item.reason.trim()) return;
                notes.push('未自动核验：' + pdfReviewItemLabel(item) + '：' + item.reason);
            });
            const invalid = Array.isArray(verification?.invalid_items) ? verification.invalid_items : [];
            invalid.forEach(item => {
                if (!item || typeof item.reason !== 'string' || !item.reason.trim()) return;
                notes.push('核验结果未采纳：' + pdfReviewItemLabel(item) + '：' + item.reason.trim());
            });
            return [...new Set(notes)];
        }

        function pdfReviewQuestionLabel(item) {
            const sourceNumber = Number(item?.source_number);
            if (Number.isInteger(sourceNumber) && sourceNumber > 0) return `第${sourceNumber}题`;
            const questionIndex = Number(item?.question_index);
            return item?.question_index != null && Number.isInteger(questionIndex) && questionIndex >= 0
                ? `第${questionIndex + 1}张题卡` : '题号未确定';
        }

        function pdfReviewPageLabel(item) {
            const pages = Array.isArray(item?.source_pages)
                ? [...new Set(item.source_pages.map(Number).filter(page => Number.isInteger(page) && page > 0))] : [];
            if (!pages.length && item?.page_index != null) {
                const pageIndex = Number(item.page_index);
                if (Number.isInteger(pageIndex) && pageIndex >= 0) pages.push(pageIndex + 1);
            }
            return pages.length ? `原卷第${pages.join('、')}页` : '';
        }

        function pdfReviewItemLabel(item) {
            const pageLabel = pdfReviewPageLabel(item);
            return pdfReviewQuestionLabel(item) + (pageLabel ? `（${pageLabel}）` : '');
        }

        function createPdfReviewQuestionLink(item, includePages = false) {
            const button = document.createElement('button');
            button.type = 'button';
            button.className = 'pdf-review-question-link text-left font-semibold underline underline-offset-2';
            button.textContent = includePages ? pdfReviewItemLabel(item) : pdfReviewQuestionLabel(item);
            const questionIndex = Number(item?.question_index);
            button.disabled = item?.question_index == null || !Number.isInteger(questionIndex) || questionIndex < 0;
            if (!button.disabled) {
                button.dataset.questionIndex = String(questionIndex);
                button.title = '点击定位到对应题卡';
                button.addEventListener('click', () => {
                    const card = document.getElementById(`parsed-card-${questionIndex}`);
                    if (!card) return;
                    card.scrollIntoView({behavior: 'smooth', block: 'start'});
                    card.tabIndex = -1;
                    card.focus({preventScroll: true});
                });
            }
            return button;
        }

        function pdfSourceExcerptTitle(item, index) {
            const reason = String(item?.reason || '请检查是否漏题或遗漏内容');
            const pageLabel = pdfReviewPageLabel(item);
            const affected = Array.isArray(item?.affected_questions) ? item.affected_questions : [];
            if (item?.scope === 'page_unassigned') {
                return `${pageLabel || '原卷页面'}，尚无法确定题号：${reason}`;
            }
            if (affected.length && ['question', 'possible_questions'].includes(item?.scope)) {
                const prefix = item.scope === 'possible_questions' ? '可能涉及' : '';
                return prefix + affected.map(pdfReviewQuestionLabel).join('、') +
                    (pageLabel ? `（${pageLabel}）` : '') + `：${reason}`;
            }
            return `原文或插图对照 ${index + 1}：${reason}`;
        }

        function pdfReviewItemsForReport(report) {
            if (!report || typeof report !== 'object') return [];
            const questions = Array.isArray(parsedQuestionsData) ? parsedQuestionsData : [];
            const matches = Array.isArray(report.source_matches) ? report.source_matches : [];
            const items = new Map();
            (Array.isArray(report.pdf_review_items) ? report.pdf_review_items : []).forEach(item => {
                const index = item?.question_index;
                if (Number.isInteger(index) && index >= 0 && index < questions.length) {
                    items.set(index, {...item});
                }
            });
            questions.forEach((question, index) => {
                const review = question?.source_review;
                const pending = parsedQuestionNeedsSourceReview(index, question);
                if (parsedQuestionWasVisionVerified(question) && !pending) {
                    items.delete(index);
                    return;
                }
                if (review?.required !== true && !pending && !items.has(index)) return;
                const existing = items.get(index);
                const display = parsedSourceReviewDisplay(index, question, report);
                const numbers = new Set(matches.filter(match => match?.question_index === index)
                    .map(match => match.source_number).filter(number => Number.isInteger(number) && number > 0));
                if (Number.isInteger(review?.source_number) && review.source_number > 0) {
                    numbers.add(review.source_number);
                }
                const pages = [...(Array.isArray(review?.source_pages) ? review.source_pages : [])];
                (Array.isArray(question?.pdf_source_figures) ? question.pdf_source_figures : []).forEach(figure => {
                    if (Number.isInteger(figure?.page_index) && figure.page_index >= 0) pages.push(figure.page_index + 1);
                });
                // A current card's required flag is sufficient to list the card,
                // but its position and model-written stem never establish the
                // original question number. Use only explicit source evidence.
                items.set(index, {
                    question_index: index,
                    source_number: existing
                        ? (Number.isInteger(existing.source_number) && existing.source_number > 0 ? existing.source_number : null)
                        : (numbers.size === 1 ? [...numbers][0] : null),
                    source_pages: Array.isArray(existing?.source_pages) ? existing.source_pages
                        : [...new Set(pages.filter(page => Number.isInteger(page) && page > 0))].sort((a, b) => a - b),
                    review_state: display.state,
                    repair_summary: display.state === 'edited' ? '' : parsedSourceRepairSummary(question),
                    reasons: display.state === 'not_checked'
                        ? ['未完成视觉核验：' + (display.reasons.length ? display.reasons.join('；')
                            : (Array.isArray(existing?.reasons) ? existing.reasons.join('；') : '尚无可采用的核验结论。'))]
                        : [(display.state === 'different' ? '模型发现差异：'
                            : display.state === 'uncertain' ? '模型尚无法确认：' : '') + display.reasons.join('；')],
                });
            });
            return [...items.values()].sort((a, b) => a.question_index - b.question_index);
        }

        function pdfSourceVerificationReportSummary(verification, report) {
            if (!verification || verification.status === 'disabled') return '';
            if (pdfReportReusesSplit(report)) {
                const history = pdfSourceVerificationReportSummary(verification);
                return history ? '此前核验记录：' + history.replace(/额外调用/g, '当时调用') : '';
            }
            const count = key => {
                const value = Number(verification[key]);
                return Number.isFinite(value) && value > 0 ? Math.floor(value) : 0;
            };
            const notes = Array.isArray(verification.notes) ? verification.notes.map(String).filter(Boolean)
                : (verification.note ? [String(verification.note)] : []);
            if (verification.status === 'failed') {
                return `自动核验额外调用 ${count('calls')} 次；` +
                    (notes.join('；') || '核验未完成，原有提取说明已保留，不影响导入。');
            }
            if (!count('calls')) {
                const skipped = Array.isArray(verification.skipped_reasons) ? verification.skipped_reasons : [];
                const reasons = [...new Set(skipped.filter(item => item && typeof item.reason === 'string')
                    .map(item => item.reason.trim()).filter(Boolean))];
                const explanation = reasons.length ? reasons.slice(0, 2).join('；')
                    : (notes.length ? notes.join('；') : '现有依据不足以自动确认');
                return count('pending')
                    ? `${explanation}；有 ${count('pending')} 题保留提取说明，不影响导入。` +
                        (reasons.length > 2 ? '其他原因可展开处理说明查看。' : '')
                    : '本地检查后，无需额外模型核验。';
            }
            const checkedSummary = verification.status === 'partial'
                ? `本地检查后，收到 ${count('checked')} 题的有效核验结论，`
                : `本地检查后，AI 核验 ${count('checked')} 题，`;
            return checkedSummary + `已确认 ${count('confirmed')} 题，` +
                `保留提取说明 ${count('pending')} 题（额外调用 ${count('calls')} 次）。` +
                (verification.status === 'partial' ? '有效结论已逐题保留，未完成的题目单独提示。' : '') +
                (count('skipped') ? `其中 ${count('skipped')} 题未执行自动核验。` : '') +
                (notes.length ? notes.join('；') : '');
        }

        function renderSourceIntegrityReport(report) {
            parsedSourceReviewReport = report;
            parsedQuestionsData.forEach((question, index) => updateParsedSourceReviewState(index));
            renderPdfFigureReviewPanel(report);
            const oldReport = document.getElementById('parsedSourceIntegrityReport');
            if (oldReport) oldReport.remove();
            const unmatched = Array.isArray(report?.unmatched_source) ? report.unmatched_source : [];
            const reviewCount = Number(report?.source_review_count || 0);
            const layoutSummary = pdfLayoutReportSummary(report?.pdf_layout, report);
            const extractionSummary = pdfExtractionReportSummary(report?.pdf_extraction, report?.pdf_vision, report?.pdf_resume, report);
            const splittingSummary = pdfProjectParseReportSummary(report, {includeOcr: !extractionSummary})
                || ((report?.pdf_project_legacy_parse || report?.pdf_project_parse) ? '' : paperSplittingReportSummary(report?.pdf_splitting, report?.pdf_question_validation));
            const verificationSummary = pdfSourceVerificationReportSummary(sourceVerificationForReport(report), report);
            const warnings = pdfLayoutWarnings(report);
            const notes = pdfLayoutNotes(report);
            const reviewItems = pdfReviewItemsForReport(report);
            if (!unmatched.length && !reviewCount && !layoutSummary && !extractionSummary && !splittingSummary && !verificationSummary && !reviewItems.length && !notes.length) return;
            const wrapper = document.getElementById('parsedQuestionsWrapper');
            if (!wrapper) return;
            const panel = document.createElement('details');
            panel.id = 'parsedSourceIntegrityReport';
            panel.className = 'rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs text-slate-600 shrink-0';
            const reportToggle = document.createElement('summary');
            reportToggle.className = 'cursor-pointer font-semibold';
            const unplacedFigures = Number(report?.pdf_layout?.unmatched_figures || 0);
            const rejectedQuestions = report?.pdf_question_validation?.rejected_count;
            reportToggle.textContent = Number.isSafeInteger(rejectedQuestions) && rejectedQuestions > 0
                ? `有 ${rejectedQuestions} 项未生成题卡 · 请对照原页检查漏题`
                : Number.isSafeInteger(unplacedFigures) && unplacedFigures > 0
                ? `有 ${unplacedFigures} 张配图未自动归位 · 查看提取说明（不影响导入）`
                : '提取说明与原文对照（可选查看，不影响导入）';
            panel.appendChild(reportToggle);
            if (splittingSummary) {
                const summary = document.createElement('p');
                summary.className = 'pdf-splitting-summary mb-2';
                summary.textContent = splittingSummary;
                panel.appendChild(summary);
            }
            if (verificationSummary) {
                const summary = document.createElement('p');
                summary.className = 'pdf-source-verification-summary mb-2 text-slate-600 whitespace-pre-wrap';
                summary.textContent = verificationSummary;
                panel.appendChild(summary);
            }
            if (reviewItems.length) {
                const heading = document.createElement('strong');
                heading.textContent = `原文对照记录（${reviewItems.length} 题）`;
                panel.appendChild(heading);
                const list = document.createElement('ul');
                list.className = 'pdf-review-question-list space-y-2 mt-2 mb-3';
                reviewItems.forEach(item => {
                    const row = document.createElement('li');
                    row.dataset.reviewState = item.review_state || 'not_checked';
                    row.appendChild(createPdfReviewQuestionLink(item, true));
                    const reason = document.createElement('span');
                    reason.className = 'whitespace-pre-wrap break-words';
                    reason.textContent = '：' + (Array.isArray(item?.reasons) && item.reasons.length
                        ? item.reasons.map(String).join('；') : '请对照原卷核对本题。') +
                        (item.repair_summary ? '；' + item.repair_summary : '');
                    row.appendChild(reason);
                    list.appendChild(row);
                });
                panel.appendChild(list);
            }
            if (layoutSummary) {
                const summary = document.createElement('p');
                summary.className = 'font-semibold mb-2';
                summary.textContent = layoutSummary;
                panel.appendChild(summary);
            }
            if (extractionSummary) {
                const summary = document.createElement('p');
                summary.className = 'pdf-extraction-summary mb-2';
                summary.textContent = extractionSummary;
                panel.appendChild(summary);
            }
            warnings.forEach(warning => {
                const line = document.createElement('p');
                line.className = 'mb-2 whitespace-pre-wrap break-words';
                line.textContent = warning;
                panel.appendChild(line);
            });
            const message = document.createElement('strong');
            message.textContent = (reviewCount && !reviewItems.length ? `有 ${reviewCount} 道题保留原文对照记录，不影响导入。` : '') +
                (unmatched.length ? `有 ${unmatched.length} 处原文或插图对照资料，请展开查看对应说明。` : '');
            if (message.textContent) panel.appendChild(message);
            unmatched.forEach((item, index) => {
                const details = createSourceExcerptDetails(item.source_excerpt, pdfSourceExcerptTitle(item, index));
                if (Array.isArray(item.affected_questions) && item.scope !== 'page_unassigned') {
                    const links = document.createElement('div');
                    links.className = 'mt-2 flex flex-wrap gap-3';
                    item.affected_questions.forEach(question => links.appendChild(createPdfReviewQuestionLink(question)));
                    details.appendChild(links);
                }
                panel.appendChild(details);
            });
            if (notes.length) {
                const details = document.createElement('details');
                details.className = 'pdf-layout-notes mt-2 text-slate-500';
                const summary = document.createElement('summary');
                summary.className = 'cursor-pointer py-1';
                summary.textContent = `处理说明（${notes.length} 项）`;
                details.appendChild(summary);
                notes.forEach(note => {
                    const line = document.createElement('p');
                    line.className = 'mt-1 whitespace-pre-wrap break-words';
                    line.textContent = note;
                    details.appendChild(line);
                });
                panel.appendChild(details);
            }
            wrapper.insertBefore(panel, wrapper.firstChild);
        }

        function appendSourceIntegrityLog(report) {
            const extractionSummary = pdfExtractionReportSummary(report?.pdf_extraction, report?.pdf_vision, report?.pdf_resume, report);
            const splittingSummary = pdfProjectParseReportSummary(report, {includeOcr: !extractionSummary})
                || ((report?.pdf_project_legacy_parse || report?.pdf_project_parse) ? '' : paperSplittingReportSummary(report?.pdf_splitting, report?.pdf_question_validation));
            if (splittingSummary) appendImportLog(splittingSummary, 'info');
            const verificationSummary = pdfSourceVerificationReportSummary(sourceVerificationForReport(report), report);
            if (verificationSummary) appendImportLog(verificationSummary, 'info');
            if (extractionSummary) appendImportLog(extractionSummary, 'info');
            const layoutSummary = pdfLayoutReportSummary(report?.pdf_layout, report);
            if (layoutSummary) {
                appendImportLog(layoutSummary, 'info');
                pdfLayoutWarnings(report).forEach(warning => appendImportLog(warning, 'info'));
            }
            if (!report?.math_locks_created) return;
            const byId = Number(report.math_locks_restored_by_id || report.math_locks_by_id || 0);
            const byContent = Number(report.math_locks_restored_by_content || report.math_locks_by_content || 0);
            const pending = Number(report.source_review_count || 0);
            appendImportLog(`公式核对：${byId} 处按定位恢复，${byContent} 处与原文对应后恢复` +
                (pending ? `；${pending} 道题保留可选提取说明，不影响导入。` : '。'), 'info');
        }
