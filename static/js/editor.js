// Sidebar Pagination & Sorting Global State
let activeSidebarTab = 'bank'; // 'bank' or 'drafts'
let currentBankPage = 1;
let currentDraftPage = 1;
const PAGE_LIMIT = 20;
let bankQuestionsLoadController = null;
let bankQuestionsLoadSequence = 0;
let bankQuestionsRetryTimer = null;
let sidebarSearchTimer = null;
const SIDEBAR_SEARCH_DELAY_MS = 300;

function cancelPendingSidebarSearch() {
    if (sidebarSearchTimer !== null) clearTimeout(sidebarSearchTimer);
    sidebarSearchTimer = null;
}

function invalidatePendingBankQuestions() {
    ++bankQuestionsLoadSequence;
    if (bankQuestionsRetryTimer) clearTimeout(bankQuestionsRetryTimer);
    bankQuestionsRetryTimer = null;
    if (bankQuestionsLoadController) bankQuestionsLoadController.abort();
    bankQuestionsLoadController = null;
    document.getElementById('questionsList')?.removeAttribute('aria-busy');
}

function runSidebarSearchImmediately() {
    cancelPendingSidebarSearch();
    currentBankPage = currentDraftPage = 1;
    if (activeSidebarTab === 'bank') loadQuestions();
    else loadDrafts();
}

function scheduleSidebarSearch() {
    cancelPendingSidebarSearch();
    // Invalidate now: an old response must not render during the debounce wait.
    invalidatePendingBankQuestions();
    currentBankPage = currentDraftPage = 1;
    sidebarSearchTimer = setTimeout(runSidebarSearchImmediately, SIDEBAR_SEARCH_DELAY_MS);
}

function bindQuestionSearchInput(input, onChange, onSuspend) {
    let composing = false;
    function refresh() {
        onChange(!input.value.trim());
    }
    input.addEventListener('compositionstart', () => {
        composing = true;
        onSuspend();
    });
    input.addEventListener('compositionend', () => {
        composing = false;
        refresh();
    });
    input.addEventListener('input', event => {
        if (composing || event.isComposing) {
            onSuspend();
            return;
        }
        refresh();
    });
    input.addEventListener('keydown', event => {
        if (event.key !== 'Enter' || composing || event.isComposing || event.keyCode === 229) return;
        event.preventDefault();
        onChange(true);
    });
}

function suspendSidebarSearch() {
    cancelPendingSidebarSearch();
    invalidatePendingBankQuestions();
}

function runSidebarSearchChange(immediate) {
    if (immediate) runSidebarSearchImmediately();
    else scheduleSidebarSearch();
}

function bindSidebarSearchInput(input) {
    bindQuestionSearchInput(input, runSidebarSearchChange, suspendSidebarSearch);
}

function setupBankSearchControls() {
    const input = document.getElementById('searchInput');
    if (input) bindSidebarSearchInput(input);
    for (const id of ['filterType', 'filterDifficulty', 'filterSort']) {
        document.getElementById(id)?.addEventListener('change', runSidebarSearchImmediately);
    }
}

function switchSidebarTab(tab) {
    activeSidebarTab = tab;

    const bankBtn = document.getElementById('sidebarTab-bank');
    const draftsBtn = document.getElementById('sidebarTab-drafts');

    if (tab === 'bank') {
        bankBtn.classList.add('active');
        draftsBtn.classList.remove('active-green');

        loadQuestions();
    } else {
        draftsBtn.classList.add('active-green');
        bankBtn.classList.remove('active');

        loadDrafts();
    }
}

const MAX_QUESTION_SEARCH_RULES = 8;

function fitQuestionFilterPopover(panelId, workspaceId, listSelector) {
    const panel = document.getElementById(panelId);
    if (!panel || panel.hidden || !panel.getClientRects().length) return;
    const viewport = window.visualViewport;
    const workspaceBottom = document.getElementById(workspaceId).getBoundingClientRect().bottom;
    const bottom = Math.min(workspaceBottom, viewport ? viewport.offsetTop + viewport.height : innerHeight);
    const {left, top} = panel.getBoundingClientRect();
    const libraryRight = document.querySelector(listSelector).getBoundingClientRect().right;
    panel.style.setProperty('--question-filter-available-width', `${Math.max(0, libraryRight - left)}px`);
    panel.style.setProperty('--question-filter-available-height', `${Math.max(0, bottom - top - 8)}px`);
}

function bindQuestionFilterPopover(panelId, keepOpenWithin, close, fit) {
    const isOpen = () => {
        const panel = document.getElementById(panelId);
        return panel && !panel.hidden && panel.getClientRects().length;
    };
    document.addEventListener('pointerdown', event => {
        if (isOpen() && event.target instanceof Element && !event.target.closest(keepOpenWithin)) close(false);
    });
    document.addEventListener('keydown', event => {
        if (event.key !== 'Escape' || event.isComposing || event.defaultPrevented || !isOpen()) return;
        event.preventDefault();
        close(true);
    });
    window.addEventListener('resize', fit);
    window.visualViewport?.addEventListener('resize', fit);
    window.visualViewport?.addEventListener('scroll', fit);
}

function createQuestionFilterChip(title, remove, exclude = false) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'bank-filter-condition';
    if (exclude) button.classList.add('is-exclusion');
    button.setAttribute('aria-label', '移除筛选条件 ' + title);
    button.setAttribute('data-tooltip', title);
    const label = document.createElement('span');
    label.className = 'bank-filter-condition-text';
    label.textContent = title;
    const close = document.createElement('span');
    close.className = 'bank-filter-condition-remove';
    close.textContent = '×';
    close.setAttribute('aria-hidden', 'true');
    button.append(label, close);
    button.addEventListener('click', remove);
    return button;
}

function readQuestionSearchRows(host) {
    return Array.from(host?.children || [], row => {
        const field = row.querySelector('[data-rule-field]');
        return {
            row, label: field.selectedOptions[0].textContent,
            field: field.value, operator: row.querySelector('[data-rule-operator]').value,
            keyword: row.querySelector('input').value
        };
    });
}

function getBankSearchRules() {
    return readQuestionSearchRows(document.getElementById('bankSearchRules'))
        .map(rule => ({...rule, keyword: rule.keyword.trim()})).filter(rule => rule.keyword);
}

function updateQuestionSearchRuleControls(host, addButton, limitMessage) {
    const full = host.children.length >= MAX_QUESTION_SEARCH_RULES;
    addButton.disabled = full;
    limitMessage.hidden = !full;
    Array.from(host.children).forEach((row, index) => row.setAttribute('aria-label', `关键词条件 ${index + 1}`));
}

function appendQuestionSearchRuleRow(host, rule, onChange, onSuspend, remove) {
    const row = document.getElementById('questionSearchRuleTemplate').content.firstElementChild.cloneNode(true);
    const input = row.querySelector('input');
    const operator = row.querySelector('[data-rule-operator]');
    row.querySelector('[data-rule-field]').value = rule.field;
    operator.value = rule.operator;
    input.value = rule.keyword;
    row.classList.toggle('is-exclusion', operator.value === 'exclude');
    bindQuestionSearchInput(input, immediate => onChange(immediate, true), onSuspend);
    row.addEventListener('change', event => {
        if (event.target.tagName !== 'SELECT') return;
        row.classList.toggle('is-exclusion', operator.value === 'exclude');
        onChange(true, Boolean(input.value.trim()));
    });
    row.querySelector('button').addEventListener('click', () => remove(row));
    host.append(row);
    return input;
}

function updateBankSearchRuleControls() {
    updateQuestionSearchRuleControls(document.getElementById('bankSearchRules'),
        document.getElementById('addBankSearchRuleBtn'), document.getElementById('bankSearchRuleLimit'));
}

function removeBankSearchRule(row) {
    const adjacent = row.nextElementSibling || row.previousElementSibling;
    const isOpen = !document.getElementById('bankFilterFields').hidden;
    row.remove();
    updateBankSearchRuleControls();
    runSidebarSearchImmediately();
    const target = isOpen ? adjacent?.querySelector('input') || document.getElementById('addBankSearchRuleBtn')
        : document.querySelector('.bank-filter-toggle');
    target?.focus();
}

function addBankSearchRule() {
    const host = document.getElementById('bankSearchRules');
    if (host.children.length >= MAX_QUESTION_SEARCH_RULES) return;
    const input = appendQuestionSearchRuleRow(host, {field:'all', operator:'include', keyword:''},
        (immediate, reload) => { if (reload) runSidebarSearchChange(immediate); },
        suspendSidebarSearch, removeBankSearchRule);
    updateBankSearchRuleControls();
    input.focus();
}

// A subdivision always carries its complete curriculum path. Legacy category
// fields and free-form tags remain separate, and selections belong to a version.
let subKnowledgeCatalog = [];
let subKnowledgeCatalogRequest = 0;
let editorSubKnowledgeByVersion = {};
let editorClassificationByVersion = {};
function normalizeSubKnowledge(value) {
    if (!Array.isArray(value)) return [];
    const seen = new Set();
    return value.filter(item => item && typeof item === 'object' && !Array.isArray(item))
        .map(item => ({ compulsory: String(item.compulsory || '').trim(),
            chapter: String(item.chapter || '').trim(), knowledge: String(item.knowledge || '').trim() }))
        .filter(item => item.compulsory && item.chapter && item.knowledge)
        .filter(item => { const key = JSON.stringify(item); if (seen.has(key)) return false; seen.add(key); return true; });
}
function subKnowledgeSignature(value) {
    return JSON.stringify(normalizeSubKnowledge(value).map(item => JSON.stringify(item)).sort());
}
function subKnowledgeVersionsSignature(value) {
    return JSON.stringify(Object.entries(value || {}).map(([version, paths]) => [version, subKnowledgeSignature(paths)])
        .filter(([, signature]) => signature !== '[]').sort((left, right) => left[0].localeCompare(right[0])));
}
function subKnowledgePathLabel(path) {
    return [path.compulsory, path.chapter, path.knowledge].join(' / ');
}
function getSubKnowledgeSelection(kind) {
    const container = document.getElementById(`${kind}SubKnowledgeOptions`);
    if (!container) return [];
    const paths = Array.from(container.querySelectorAll('input[type="checkbox"]:checked')).map(input => {
        try { return JSON.parse(input.value); } catch (_) { return null; }
    });
    return normalizeSubKnowledge(paths);
}
function getEditorSubKnowledge() { return getSubKnowledgeSelection('edit'); }
function getFilterSubKnowledge() { return getSubKnowledgeSelection('filter'); }
function directorySubKnowledgePaths() {
    const result = [];
    Object.entries(categoryTree || {}).forEach(([compulsory, chapters]) => {
        Object.entries(chapters || {}).forEach(([chapter, values]) => {
            if (Array.isArray(values)) values.forEach(knowledge => result.push({compulsory, chapter, knowledge}));
        });
    });
    return normalizeSubKnowledge(result);
}
function refreshSubKnowledgeSummary(kind) {
    const summary = document.getElementById(`${kind}SubKnowledgeSummary`);
    if (!summary) return;
    const count = getSubKnowledgeSelection(kind).length;
    summary.textContent = count ? `细分知识点（已选 ${count} 项）` : '细分知识点（可多选）';
}
function searchSubKnowledgeOptions(kind, value) {
    const container = document.getElementById(`${kind}SubKnowledgeOptions`);
    const query = String(value || '').trim().toLowerCase();
    if (container) Array.from(container.querySelectorAll('label')).forEach(label => {
        label.hidden = Boolean(query) && !label.textContent.toLowerCase().includes(query);
    });
}
function renderSubKnowledgeOptions(kind, selected = null) {
    const container = document.getElementById(`${kind}SubKnowledgeOptions`);
    if (!container) return;
    const paths = normalizeSubKnowledge(selected === null ? getSubKnowledgeSelection(kind) : selected);
    const checked = new Set(paths.map(path => JSON.stringify(path)));
    const candidates = normalizeSubKnowledge([...paths, ...directorySubKnowledgePaths(), ...subKnowledgeCatalog]);
    container.replaceChildren();
    candidates.forEach(path => {
        const label = document.createElement('label');
        label.className = 'sub-knowledge-option';
        const input = document.createElement('input');
        input.type = 'checkbox';
        input.value = JSON.stringify(path);
        input.checked = checked.has(input.value);
        input.addEventListener('change', () => {
            refreshSubKnowledgeSummary(kind);
            if (kind === 'edit') {
                if (window.activeCurriculumVersion) editorSubKnowledgeByVersion[window.activeCurriculumVersion] = getEditorSubKnowledge();
                renderEditorPaperMeta();
                refreshEditorFeedback();
            } else if (kind === 'filter') {
                currentBankPage = currentDraftPage = 1;
                updateBankFilterSummary();
                if (activeSidebarTab === 'bank') loadQuestions(); else loadDrafts();
            } else if (kind === 'paper' && typeof window.onPaperFilterChange === 'function') {
                window.onPaperFilterChange('sub_knowledge', getSubKnowledgeSelection(kind));
            }
        });
        const text = document.createElement('span');
        text.textContent = subKnowledgePathLabel(path);
        label.append(input, text);
        container.appendChild(label);
    });
    if (!candidates.length) {
        const empty = document.createElement('p');
        empty.className = 'sub-knowledge-empty';
        empty.textContent = '当前目录暂无候选，可填写完整路径添加。';
        container.appendChild(empty);
    }
    refreshSubKnowledgeSummary(kind);
    searchSubKnowledgeOptions(kind, document.getElementById(`${kind}SubKnowledgeSearch`)?.value);
}
function setEditorSubKnowledge(value) {
    const paths = normalizeSubKnowledge(value);
    const version = window.activeCurriculumVersion || window.editorCurriculumVersion;
    if (version) editorSubKnowledgeByVersion[version] = paths;
    renderSubKnowledgeOptions('edit', paths);
}
function resetEditorSubKnowledge() {
    editorSubKnowledgeByVersion = {};
    editorClassificationByVersion = {};
    window.editorCurriculumVersion = window.activeCurriculumVersion || '';
    setEditorSubKnowledge([]);
}
function hydrateEditorSubKnowledge(record, isDraft = false) {
    editorSubKnowledgeByVersion = {};
    editorClassificationByVersion = isDraft && record?.classification_by_version ? {...record.classification_by_version} : {};
    if (isDraft && record && record.sub_knowledge_by_version) {
        Object.entries(record.sub_knowledge_by_version).forEach(([version, paths]) => {
            editorSubKnowledgeByVersion[version] = normalizeSubKnowledge(paths);
        });
    }
    window.editorCurriculumVersion = isDraft ? (window.activeCurriculumVersion || '')
        : (record?.active_version_code || window.activeCurriculumVersion || '');
    if (window.editorCurriculumVersion) editorClassificationByVersion[window.editorCurriculumVersion] = {
        category_compulsory: document.getElementById('editCompulsory')?.value || '',
        category_chapter: document.getElementById('editChapter')?.value || '',
        category_knowledge: document.getElementById('editKnowledge')?.value || ''
    };
    setEditorSubKnowledge(isDraft ? subKnowledgeForDraft(record) : record?.sub_knowledge || []);
}
function editorSubKnowledgeVersionSnapshot() {
    const result = {};
    Object.entries(editorSubKnowledgeByVersion).forEach(([version, paths]) => { result[version] = normalizeSubKnowledge(paths); });
    const version = window.activeCurriculumVersion || window.editorCurriculumVersion;
    if (version) result[version] = getEditorSubKnowledge();
    return result;
}
function editorClassificationVersionSnapshot() {
    const result = JSON.parse(JSON.stringify(editorClassificationByVersion));
    const version = window.editorCurriculumVersion || window.activeCurriculumVersion;
    if (version) result[version] = {
        category_compulsory: document.getElementById('editCompulsory')?.value || '',
        category_chapter: document.getElementById('editChapter')?.value || '',
        category_knowledge: document.getElementById('editKnowledge')?.value || ''
    };
    return result;
}
function draftClassification(draft) {
    const version = window.activeCurriculumVersion || '';
    return draft?.classification_by_version?.[version]
        || (!draft?.version_code || draft.version_code === version ? draft : {});
}
function addEditorSubKnowledge() {
    const fields = ['Compulsory', 'Chapter', 'Knowledge'].map(key => document.getElementById(`editSubKnowledgeCustom${key}`));
    if (fields.some(field => !field || !field.value.trim())) {
        showToast('请填写细分知识点的学段、章节和小节完整路径。', 'info');
        fields.find(field => field && !field.value.trim())?.focus();
        return;
    }
    const path = {compulsory: fields[0].value, chapter: fields[1].value, knowledge: fields[2].value};
    setEditorSubKnowledge([...getEditorSubKnowledge(), path]);
    fields.forEach(field => { field.value = ''; });
    const picker = document.getElementById('editSubKnowledgePicker');
    if (picker) picker.open = true;
    renderEditorPaperMeta();
    refreshEditorFeedback();
}
function subKnowledgeForDraft(draft) {
    const version = window.activeCurriculumVersion || '';
    const stored = draft && draft.sub_knowledge_by_version;
    if (stored && typeof stored === 'object' && version) return normalizeSubKnowledge(stored[version]);
    return draft && draft.version_code && draft.version_code === version ? normalizeSubKnowledge(draft.sub_knowledge) : [];
}
function matchesQuestionCurriculumFilters(item, filters) {
    const path = {compulsory: item.category_compulsory || '', chapter: item.category_chapter || '', knowledge: item.category_knowledge || ''};
    return ['compulsory', 'chapter', 'knowledge'].every(key => !filters[key] || path[key] === filters[key]);
}
function renderSubKnowledgeBadges(value, compact = false) {
    const paths = normalizeSubKnowledge(value);
    if (!paths.length) return '';
    const shown = compact ? paths.slice(0, 2) : paths;
    const badges = shown.map(path => `<span class="sub-knowledge-badge" title="${window.MathBankSafe.escapeAttribute(subKnowledgePathLabel(path))}">细分：${window.MathBankSafe.escapeText(subKnowledgePathLabel(path))}</span>`).join('');
    const more = compact && paths.length > shown.length ? `<span class="sub-knowledge-badge" title="${window.MathBankSafe.escapeAttribute(paths.map(subKnowledgePathLabel).join('；'))}">+${paths.length - shown.length}</span>` : '';
    return `<div class="sub-knowledge-badges">${badges}${more}</div>`;
}
async function loadSubKnowledgeCatalog() {
    const request = ++subKnowledgeCatalogRequest;
    const response = await fetch('/api/config/sub-knowledge');
    if (!response.ok) throw new Error('细分知识点目录加载失败');
    const data = await response.json();
    if (request !== subKnowledgeCatalogRequest) return null;
    const previousVersion = window.activeCurriculumVersion || window.editorCurriculumVersion;
    const nextVersion = typeof data.version_code === 'string' ? data.version_code : '';
    if (!nextVersion) throw new Error('教材版本信息缺失');
    const versionChanged = Boolean(previousVersion && previousVersion !== nextVersion);
    const editorWasModified = typeof isEditorModified === 'function' && isEditorModified();
    if (previousVersion) editorSubKnowledgeByVersion[previousVersion] = getEditorSubKnowledge();
    window.activeCurriculumVersion = nextVersion;
    subKnowledgeCatalog = normalizeSubKnowledge(data.sub_knowledge);
    if (versionChanged) {
        setEditorSubKnowledge(editorSubKnowledgeByVersion[nextVersion] || []);
        // A clean question may now reload its new-version mirror. Preserve a
        // dirty session and require its original version before saving it.
        if (!editorWasModified && originalQuestionState) {
            originalQuestionState.sub_knowledge = getEditorSubKnowledge();
            originalQuestionState.sub_knowledge_by_version = editorSubKnowledgeVersionSnapshot();
        }
        renderSubKnowledgeOptions('filter', []);
        currentBankPage = currentDraftPage = 1;
        if (window.PaperStore) window.PaperStore.filters.sub_knowledge = [];
    } else {
        renderSubKnowledgeOptions('edit');
        renderSubKnowledgeOptions('filter');
    }
    if (!window.editorCurriculumVersion) window.editorCurriculumVersion = nextVersion;
    if (window.PaperStore) renderSubKnowledgeOptions('paper', window.PaperStore.filters.sub_knowledge || []);
    return {...data, version_changed: versionChanged};
}
Object.assign(window, {normalizeSubKnowledge, subKnowledgeSignature, subKnowledgeVersionsSignature, subKnowledgePathLabel, getEditorSubKnowledge,
    getFilterSubKnowledge, getSubKnowledgeSelection, renderSubKnowledgeOptions, setEditorSubKnowledge,
    resetEditorSubKnowledge, hydrateEditorSubKnowledge, editorSubKnowledgeVersionSnapshot,
    editorClassificationVersionSnapshot, draftClassification,
    searchSubKnowledgeOptions, addEditorSubKnowledge, loadSubKnowledgeCatalog, subKnowledgeForDraft,
    matchesQuestionCurriculumFilters, renderSubKnowledgeBadges});

// Formatting operates on one editor snapshot; delayed replies cannot replace
// newer typing or a different question/draft, and never advance the saved state.
async function normalizeEditorFractions(target, button) {
    if (!['editContent', 'editAnswerMarkdown'].includes(target)) return;
    const input = document.getElementById(target);
    if (!input || !button || button.disabled) return;
    const source = input.value;
    if (!source.trim()) {
        showToast('请先输入需要规范分式的内容。', 'info');
        return;
    }
    const session = EditorState.snapshot();
    let edited = false;
    const markEdited = () => { edited = true; };
    input.addEventListener('input', markEdited);
    button.disabled = true;
    button.setAttribute('aria-busy', 'true');
    try {
        const form = new FormData();
        form.append('text', source);
        const response = await fetch('/api/format/fractions', { method: 'POST', body: form });
        if (!response.ok) throw new Error('fraction formatting failed');
        const result = await response.json();
        if (!EditorState.isCurrent(session)) return;
        if (edited || input.value !== source) {
            showToast('内容已变化，请重新点击“规范分式”。', 'info');
            return;
        }
        if (typeof result.text !== 'string') throw new Error('invalid formatting response');
        if (result.text === source) {
            showToast('未发现可调整的分式；仅处理完整数学环境中的标准分式。', 'info');
            return;
        }
        input.value = result.text;
        input.dispatchEvent(new Event('input', { bubbles: true }));
        if (typeof refreshEditorFeedback === 'function') refreshEditorFeedback();
        showToast('分式已规范，请核对预览后保存。', 'success');
    } catch (error) {
        if (EditorState.isCurrent(session)) {
            showToast('分式规范失败，原内容已保留，请稍后重试。', 'error');
        }
    } finally {
        input.removeEventListener('input', markEdited);
        button.disabled = false;
        button.removeAttribute('aria-busy');
    }
}
window.normalizeEditorFractions = normalizeEditorFractions;

// Shared point directory and picker. Names, paths and evidence are text nodes;
// selecting a point never changes the question's curriculum location or tags.
const knowledgePointCatalogCache = new Map();
const knowledgePointViews = new Map();
const knowledgePointNames = new Map();
function knowledgePointVersion() { return window.activeCurriculumVersion || window.editorCurriculumVersion || 'A'; }
function knowledgePointName(code) { return knowledgePointNames.get(code) || code; }
function knowledgePointNode(tag, text = '', className = '') {
    const node = document.createElement(tag); node.textContent = text;
    if (className) node.className = className;
    return node;
}
function knowledgePointButton(text, action) {
    const node = knowledgePointNode('button', text, 'glass-btn mb-kp-button'); node.type = 'button';
    node.addEventListener('click', event => { event.stopPropagation(); action(event); }); return node;
}
function currentKnowledgePointLocation(kind) {
    if (kind === 'paper') {
        const f = window.PaperStore?.filters || {};
        return {compulsory: f.compulsory || '', chapter: f.chapter || '', knowledge: f.knowledge || ''};
    }
    const prefix = kind === 'edit' ? 'edit' : 'filter';
    return {compulsory: document.getElementById(prefix + 'Compulsory')?.value || '',
        chapter: document.getElementById(prefix + 'Chapter')?.value || '',
        knowledge: document.getElementById(prefix + 'Knowledge')?.value || ''};
}
async function loadKnowledgePointCatalog(force = false) {
    const version = knowledgePointVersion();
    let entry = knowledgePointCatalogCache.get(version);
    if (!force && entry?.ready) {
        entry.items.forEach(item => knowledgePointNames.set(item.code, item.name));
        return entry.items;
    }
    if (!force && entry?.promise) return entry.promise;
    entry = {items: entry?.items || [], hierarchy: entry?.hierarchy || [], ready: false, error: '', promise: null};
    knowledgePointCatalogCache.set(version, entry);
    entry.promise = (async () => {
        try {
            const items = [], codes = new Set();
            let total = null, hierarchy = [];
            while (total === null || items.length < total) {
                const offset = items.length;
                const params = new URLSearchParams({version_code: version, limit: '1000', offset: String(offset)});
                const response = await fetch('/api/knowledge-points?' + params.toString());
                if (!response.ok) throw new Error('知识点目录加载失败');
                const data = await response.json();
                if (!data || !Array.isArray(data.items) || data.items.length > 1000
                    || !Number.isSafeInteger(data.total) || data.total < 0
                    || (data.version_code !== undefined && data.version_code !== version)
                    || (data.offset !== undefined && data.offset !== offset)) throw new Error('知识点目录响应无效');
                if (total !== null && data.total !== total) throw new Error('知识点目录已变化，请重新加载');
                total = data.total;
                if (offset === 0 && data.hierarchy !== undefined) {
                    if (!Array.isArray(data.hierarchy)) throw new Error('知识点目录层级无效');
                    const locations = new Set();
                    for (const row of data.hierarchy) {
                        if (!row || !['compulsory','chapter','knowledge'].every(field => typeof row[field] === 'string' && row[field].trim())
                            || !Array.isArray(row.ancestors) || row.ancestors.some(value => typeof value !== 'string' || !value.trim())
                            || new Set(row.ancestors).size !== row.ancestors.length || row.ancestors.includes(row.knowledge)) {
                            throw new Error('知识点目录层级无效');
                        }
                        const key = JSON.stringify([row.compulsory,row.chapter,row.knowledge]);
                        if (locations.has(key)) throw new Error('知识点目录层级重复');
                        locations.add(key);
                    }
                    hierarchy = data.hierarchy;
                }
                if (!data.items.length && items.length < total) throw new Error('知识点目录不完整，请重新加载');
                for (const item of data.items) {
                    if (!item || typeof item.code !== 'string' || !item.code.trim()
                        || typeof item.name !== 'string' || !item.name.trim() || codes.has(item.code)) {
                        throw new Error('知识点目录编码重复或项目无效');
                    }
                    codes.add(item.code); items.push(item);
                }
                if (items.length > total) throw new Error('知识点目录数量不一致');
            }
            // Publish one complete catalogue. A failed later page must never
            // replace the last complete cache with a partial tree.
            entry.items = items;
            entry.hierarchy = hierarchy;
            if (knowledgePointCatalogCache.get(version) === entry && version === knowledgePointVersion()) {
                items.forEach(item => knowledgePointNames.set(item.code, item.name));
            }
            entry.ready = true;
            return entry.items;
        } catch (error) { entry.error = error.message; throw error; }
        finally {
            entry.promise = null;
            if (knowledgePointCatalogCache.get(version) === entry && version === knowledgePointVersion()) renderKnowledgePointViews();
        }
    })();
    renderKnowledgePointViews();
    return entry.promise;
}
function reloadBankKnowledgePointFilters() {
    currentBankPage = currentDraftPage = 1;
    updateBankFilterSummary();
    if (activeSidebarTab === 'bank') loadQuestions(); else loadDrafts();
}
function updateKnowledgePointFilter(kind, patch) {
    KnowledgePointState.setFilter(kind, patch);
    renderKnowledgePointPicker(kind);
    if (kind === 'paper' && typeof window.onPaperFilterChange === 'function') {
        window.onPaperFilterChange('knowledge_point_codes', KnowledgePointState.filter(kind).knowledge_point_codes);
    } else reloadBankKnowledgePointFilters();
}
function positionKnowledgePointPicker(view) {
    if (view.picker.hidden) return;
    const anchor = view.toggle.getBoundingClientRect();
    if (!anchor.width || !anchor.height) { setKnowledgePointPickerOpen(view, false); return; }
    const viewport = window.visualViewport;
    const leftEdge = (viewport?.offsetLeft || 0) + 12;
    const topEdge = (viewport?.offsetTop || 0) + 12;
    const rightEdge = leftEdge + (viewport?.width || innerWidth) - 24;
    const bottomEdge = topEdge + (viewport?.height || innerHeight) - 24;
    const width = Math.min(520, rightEdge - leftEdge);
    const below = Math.max(0, bottomEdge - anchor.bottom - 6);
    const above = Math.max(0, anchor.top - topEdge - 6);
    const preferredHeight = view.options.classList.contains('mb-kp-tree') ? 660 : 430;
    const opensBelow = below >= Math.min(preferredHeight, above);
    const maximumHeight = Math.max(44, Math.min(preferredHeight, opensBelow ? below : above));
    view.picker.style.width = width + 'px';
    view.picker.style.left = Math.max(leftEdge, Math.min(anchor.left, rightEdge - width)) + 'px';
    view.picker.style.setProperty('--mb-kp-panel-height', maximumHeight + 'px');
    const height = view.picker.getBoundingClientRect().height;
    const top = opensBelow ? anchor.bottom + 6 : anchor.top - 6 - height;
    view.picker.style.top = Math.max(topEdge, Math.min(top, bottomEdge - height)) + 'px';
}
function setKnowledgePointPickerOpen(view, open) {
    if (open) knowledgePointViews.forEach(other => { if (other !== view) setKnowledgePointPickerOpen(other, false); });
    view.picker.open = Boolean(open); view.picker.hidden = !open;
    view.toggle.setAttribute('aria-expanded', String(Boolean(open)));
    view.host.classList.toggle('mb-kp-open', Boolean(open));
    if (open) {
        view.panel.scrollTop = 0; renderKnowledgePointOptions(view);
        loadKnowledgePointCatalog().catch(() => {});
        view.search.focus({preventScroll: true});
    }
}
function mountKnowledgePointPicker(kind, host) {
    if (!host) return;
    const old = knowledgePointViews.get(kind);
    if (old?.host === host && host.childNodes.length) { renderKnowledgePointPicker(kind); return; }
    old?.picker.remove();
    const view = {host, kind, query: old?.query || '', scope: old?.scope || 'current', page: old?.page || 0, menuCode: '',
        treeExpanded: old?.treeExpanded || new Map()};
    host.replaceChildren();
    host.classList.add('mb-knowledge-point-field');
    host.classList.toggle('mb-kp-edit', kind === 'edit');
    host.classList.remove('mb-kp-open', 'mb-kp-create-open');
    const header = knowledgePointNode('div', '', 'mb-kp-header');
    const heading = knowledgePointNode('div', '知识点', 'mb-kp-heading');
    view.selected = knowledgePointNode('div', '', 'mb-kp-selected');
    view.selected.setAttribute('aria-live', 'polite');
    view.menu = knowledgePointNode('div', '', 'mb-kp-menu');
    view.menu.hidden = true;
    view.picker = knowledgePointNode('div', '', 'mb-kp-picker'); view.picker.id = 'mb-kp-picker-' + kind;
    view.picker.open = false; view.picker.hidden = true;
    view.toggle = knowledgePointButton(kind === 'edit' ? '选择知识点' : '选择／设置', () => setKnowledgePointPickerOpen(view, view.picker.hidden));
    view.toggle.classList.add('mb-kp-toggle'); view.toggle.setAttribute('aria-controls', view.picker.id);
    view.toggle.setAttribute('aria-expanded', 'false');
    header.append(heading, view.toggle, view.selected); host.append(header);
    if (kind === 'edit') {
        view.aiClassify = knowledgePointButton('AI 分类', () => { window.openClassifyModal(); window.runAIClassify(); });
        view.aiClassify.setAttribute('data-tooltip', '使用同一分类模型分析教材定位、题型与知识点');
        header.insertBefore(view.aiClassify, view.selected);
    }
    const panel = knowledgePointNode('div', '', 'mb-kp-panel'); view.panel = panel; view.picker.append(panel);
    if (kind !== 'edit') {
        const controls = knowledgePointNode('div', '', 'mb-kp-filter-controls');
        [['knowledge_point_mode', '匹配方式', [['any','任意一个'],['all','同时包含全部']]],
            ['knowledge_point_role', '考查作用', [['main','主要考查'],['all','包括辅助']]]].forEach(([key, title, options]) => {
                const label = knowledgePointNode('label', title); const select = document.createElement('select');
                select.className = 'glass-select'; select.setAttribute('aria-label', title);
                options.forEach(([value, text]) => { const option = knowledgePointNode('option', text); option.value = value; select.append(option); });
                select.addEventListener('change', () => updateKnowledgePointFilter(kind, {[key]: select.value}));
                view[key] = select; label.append(select); controls.append(label);
            });
        const unlabelled = knowledgePointNode('label', '', 'mb-kp-check');
        view.unlabeled = document.createElement('input'); view.unlabeled.type = 'checkbox';
        view.unlabeled.addEventListener('change', () => updateKnowledgePointFilter(kind,
            {knowledge_point_unlabeled: view.unlabeled.checked, ...(view.unlabeled.checked ? {knowledge_point_codes: []} : {})}));
        unlabelled.append(view.unlabeled, knowledgePointNode('span','未标注')); controls.append(unlabelled); view.controls = controls;
    }
    const tools = knowledgePointNode('div', '', 'mb-kp-tools');
    view.current = knowledgePointButton('本节推荐', () => { view.scope = 'current'; view.query = ''; view.page = 0; view.options.scrollTop = 0; renderKnowledgePointPicker(kind); });
    view.global = knowledgePointButton('全库目录', () => { view.scope = 'global'; view.query = ''; view.page = 0; view.options.scrollTop = 0; renderKnowledgePointPicker(kind); });
    view.search = document.createElement('input'); view.search.type = 'search'; view.search.className = 'glass-input';
    view.search.placeholder = '搜索知识点名称，编码用 #1230';
    view.search.setAttribute('aria-label','搜索知识点名称，按编码查找请输入井号加完整编码');
    view.search.addEventListener('input', () => { view.query = view.search.value; view.scope = 'global'; view.page = 0; view.options.scrollTop = 0; renderKnowledgePointOptions(view); });
    tools.append(view.current, view.global, view.search); panel.append(tools);
    view.info = knowledgePointNode('div', '', 'mb-kp-info'); view.options = knowledgePointNode('div', '', 'mb-kp-options');
    view.pager = knowledgePointNode('div', '', 'mb-kp-pager');
    view.previous = knowledgePointButton('上一组', () => { view.page -= 1; view.options.scrollTop = 0; renderKnowledgePointOptions(view); });
    view.pageLabel = knowledgePointNode('span'); view.next = knowledgePointButton('下一组', () => { view.page += 1; view.options.scrollTop = 0; renderKnowledgePointOptions(view); });
    view.pager.append(view.previous, view.pageLabel, view.next); panel.append(view.info, view.options, view.pager);
    if (view.controls) panel.append(view.controls);
    (host.closest('[role="dialog"]') || document.body).append(view.picker);
    host.append(view.menu);
    if (kind === 'edit') {
        view.aiClassify.disabled = Boolean(KnowledgePointState.busy);
        const create = document.createElement('details'); create.className = 'mb-kp-create'; create.append(knowledgePointNode('summary','自定义'));
        create.addEventListener('toggle', () => host.classList.toggle('mb-kp-create-open', create.open));
        const nameLabel = knowledgePointNode('label','知识点名称'); view.createName = document.createElement('input'); view.createName.className = 'glass-input'; nameLabel.append(view.createName);
        const aliasLabel = knowledgePointNode('label','别名（每行一个，可不填）'); view.createAliases = document.createElement('textarea'); view.createAliases.className = 'glass-input'; view.createAliases.rows = 2; aliasLabel.append(view.createAliases);
        const pathLabel = knowledgePointNode('label', '', 'mb-kp-check'); view.createPath = document.createElement('input'); view.createPath.type = 'checkbox';
        pathLabel.append(view.createPath, knowledgePointNode('span','关联当前教材位置（可选）'));
        view.createError = knowledgePointNode('div', '', 'mb-kp-info'); view.createError.setAttribute('role','alert');
        view.createButton = knowledgePointButton('新增并选用', () => createEditorKnowledgePoint(view));
        create.append(nameLabel, aliasLabel, pathLabel, view.createError, view.createButton); host.insertBefore(create, view.menu);
    }
    knowledgePointViews.set(kind, view); renderKnowledgePointPicker(kind);
}
function knowledgePointMatchesQuery(point, query) {
    if (query.startsWith('#')) {
        const code = query.slice(1).trim();
        return [point.code, ...(Array.isArray(point.source_codes) ? point.source_codes : [])]
            .some(value => typeof value === 'string' && value.toLowerCase() === code);
    }
    return [point.name, point.original_name || '', ...(Array.isArray(point.aliases) ? point.aliases : [])]
        .some(value => String(value).toLowerCase().includes(query));
}
// Curriculum paths are recommendations, not selectable parent points. Keep
// their real version and directory order, and discard only redundant parent
// mappings for the same point; a point can still appear in several leaf paths.
function buildKnowledgePointTree(items, version, curriculum = {}, hierarchy = []) {
    const makeBranch = (label, path, order = Number.MAX_SAFE_INTEGER) => ({label, path,
        key: JSON.stringify([version, ...path]), order, children: new Map(), points: new Map()});
    const root = makeBranch('', []);
    const numberOf = label => String(label).match(/^(\d+(?:\.\d+)+)(?:\s|$)/)?.[1] || '';
    const ensure = (parent, label, order = Number.MAX_SAFE_INTEGER) => {
        if (!parent.children.has(label)) parent.children.set(label, makeBranch(label, [...parent.path, label], order));
        return parent.children.get(label);
    };
    const books = Object.keys(curriculum || {});
    const at = (values, value) => { const index = values.indexOf(value); return index < 0 ? Number.MAX_SAFE_INTEGER : index; };
    const sectionHierarchy = new Map((Array.isArray(hierarchy) ? hierarchy : []).map(row =>
        [JSON.stringify([row.compulsory,row.chapter,row.knowledge]),row.ancestors]));
    const ancestorsOf = path => sectionHierarchy.get(JSON.stringify([path.compulsory,path.chapter,path.knowledge]));
    (Array.isArray(items) ? items : []).forEach(point => {
        if (!point || typeof point.code !== 'string' || typeof point.name !== 'string') return;
        const paths = (Array.isArray(point.curriculum_paths) ? point.curriculum_paths : []).filter(path =>
            path && path.version_code === version && typeof path.compulsory === 'string' && path.compulsory
            && typeof path.chapter === 'string' && path.chapter);
        const specific = paths.filter(path => !paths.some(other => other !== path
            && other.compulsory === path.compulsory && other.chapter === path.chapter
            && ((!path.knowledge && other.knowledge)
                || (path.knowledge && path.knowledge === other.knowledge && path.level === 'parent' && other.level === 'leaf')
                || (path.knowledge && ancestorsOf(other)?.includes(path.knowledge)))));
        if (!specific.length) {
            ensure(root, '未关联当前教材').points.set(point.code, point);
            return;
        }
        specific.forEach(path => {
            const chapters = curriculum?.[path.compulsory] || {};
            let branch = ensure(root, path.compulsory, at(books, path.compulsory));
            branch = ensure(branch, path.chapter, at(Object.keys(chapters), path.chapter));
            if (path.knowledge) {
                const sections = Array.isArray(chapters[path.chapter]) ? chapters[path.chapter] : [];
                const ancestors = ancestorsOf(path);
                (ancestors || []).forEach(ancestor => { branch = ensure(branch, ancestor, at(sections, ancestor)); });
                branch = ensure(branch, path.knowledge, at(sections, path.knowledge));
                const sectionNumber = numberOf(path.knowledge);
                const referenceNumber = numberOf(path.reference_section);
                if (!ancestors && path.level === 'leaf' && sectionNumber && referenceNumber.startsWith(sectionNumber + '.')) {
                    branch = ensure(branch, path.reference_section);
                }
            }
            branch.points.set(point.code, point);
        });
    });
    const finalize = branch => {
        const codes = new Set(branch.points.keys());
        const children = [...branch.children.values()].sort((left, right) => left.order - right.order
            || left.label.localeCompare(right.label, 'zh-CN', {numeric: true})).map(child => {
                const result = finalize(child); result.codes.forEach(code => codes.add(code)); return result;
            });
        return {...branch, children, points: [...branch.points.values()], codes, count: codes.size};
    };
    return finalize(root).children;
}
function knowledgePointPathMatchesLocation(path, version, location, hierarchy = []) {
    if (!path || path.version_code !== version || path.compulsory !== location.compulsory || path.chapter !== location.chapter) return false;
    if (!location.knowledge || path.knowledge === location.knowledge) return true;
    return (Array.isArray(hierarchy) ? hierarchy : []).some(row => row.compulsory === path.compulsory
        && row.chapter === path.chapter && row.knowledge === path.knowledge && row.ancestors.includes(location.knowledge));
}
function toggleKnowledgePointSelection(view, point) {
    if (view.kind === 'edit') {
        if (KnowledgePointState.busy) return;
        const selected = KnowledgePointState.snapshot().some(item => item.code === point.code);
        if (selected) KnowledgePointState.remove(point.code); else KnowledgePointState.add({code: point.code, name: point.name});
    } else {
        const selected = KnowledgePointState.filter(view.kind).knowledge_point_codes;
        updateKnowledgePointFilter(view.kind, {knowledge_point_unlabeled: false,
            knowledge_point_codes: selected.includes(point.code) ? selected.filter(code => code !== point.code) : [...selected, point.code]});
    }
}
function knowledgePointOption(view, point, selected, tree = false) {
    const isSelected = selected.includes(point.code);
    const option = tree ? knowledgePointNode('label', '', 'mb-kp-option mb-kp-tree-leaf')
        : knowledgePointButton('', () => toggleKnowledgePointSelection(view, point));
    option.classList.add('mb-kp-option'); option.dataset.kpCode = point.code; option.dataset.code = point.code;
    option.setAttribute('aria-pressed', String(isSelected));
    if (tree) {
        const checkbox = document.createElement('input'); checkbox.type = 'checkbox'; checkbox.checked = isSelected;
        checkbox.className = 'mb-kp-tree-checkbox'; checkbox.disabled = view.kind === 'edit' && Boolean(KnowledgePointState.busy);
        checkbox.addEventListener('change', () => {
            const restoreFocus = document.activeElement === checkbox;
            toggleKnowledgePointSelection(view, point);
            if (restoreFocus) {
                const replacement = [...view.options.querySelectorAll('.mb-kp-tree-leaf')].find(node =>
                    node.dataset.kpCode === point.code && node.dataset.treePath === option.dataset.treePath);
                replacement?.querySelector('input')?.focus({preventScroll: true});
            }
        });
        option.append(checkbox);
    } else option.disabled = view.kind === 'edit' && Boolean(KnowledgePointState.busy);
    option.append(knowledgePointNode('span', point.name));
    return option;
}
function renderKnowledgePointTree(view, roots, selected, location) {
    const version = knowledgePointVersion();
    if (!view.treeExpanded.has(version) && roots.length && !view.picker.hidden) {
        const expanded = new Set();
        let branches = roots;
        const hierarchy = knowledgePointCatalogCache.get(version)?.hierarchy || [];
        const ancestors = hierarchy.find(row => row.compulsory === location.compulsory && row.chapter === location.chapter
            && row.knowledge === location.knowledge)?.ancestors || [];
        const wanted = [location.compulsory, location.chapter, ...ancestors, location.knowledge];
        // Open the current path initially; with no location, show a first
        // concrete path so the tree immediately includes selectable leaves.
        for (let depth = 0; branches.length; depth += 1) {
            const branch = branches.find(item => item.label === wanted[depth]) || branches[0];
            expanded.add(branch.key); branches = branch.children;
        }
        view.treeExpanded.set(version, expanded);
    }
    const expanded = view.treeExpanded.get(version) || new Set();
    const list = knowledgePointNode('ul', '', 'mb-kp-tree-list');
    list.setAttribute('aria-label','按当前教材查找知识点');
    const appendBranch = (parent, branch, depth) => {
        const row = knowledgePointNode('li', '', 'mb-kp-tree-branch');
        const toggle = knowledgePointButton('', () => {
            if (expanded.has(branch.key)) expanded.delete(branch.key); else expanded.add(branch.key);
            const scrollTop = view.options.scrollTop;
            renderKnowledgePointOptions(view); view.options.scrollTop = scrollTop;
            const replacement = [...view.options.querySelectorAll('.mb-kp-tree-toggle')].find(node => node.dataset.treeKey === branch.key);
            replacement?.focus({preventScroll: true});
        });
        toggle.classList.add('mb-kp-tree-toggle'); toggle.dataset.treeKey = branch.key;
        toggle.setAttribute('aria-expanded', String(expanded.has(branch.key)));
        toggle.setAttribute('aria-label', `${branch.label}，${branch.count} 个知识点，${expanded.has(branch.key) ? '收起' : '展开'}`);
        toggle.style.setProperty('--mb-kp-tree-depth', String(depth));
        const arrow = knowledgePointNode('i', '', 'fa-solid fa-chevron-right mb-kp-tree-arrow'); arrow.setAttribute('aria-hidden','true');
        toggle.append(arrow, knowledgePointNode('span', branch.label, 'mb-kp-tree-label'),
            knowledgePointNode('span', String(branch.count), 'mb-kp-tree-count'));
        row.append(toggle);
        if (expanded.has(branch.key)) {
            const group = knowledgePointNode('ul', '', 'mb-kp-tree-list');
            branch.children.forEach(child => appendBranch(group, child, depth + 1));
            branch.points.forEach(point => {
                const leaf = knowledgePointNode('li'); const option = knowledgePointOption(view, point, selected, true);
                option.dataset.treePath = branch.key;
                option.style.setProperty('--mb-kp-tree-depth', String(depth + 1)); leaf.append(option); group.append(leaf);
            });
            row.append(group);
        }
        parent.append(row);
    };
    roots.forEach(branch => appendBranch(list, branch, 0)); view.options.append(list);
}
function renderKnowledgePointOptions(view) {
    const entry = knowledgePointCatalogCache.get(knowledgePointVersion());
    const location = currentKnowledgePointLocation(view.kind);
    view.current.disabled = !location.compulsory || !location.chapter;
    if (view.search.value !== view.query) view.search.value = view.query;
    const query = view.query.trim().toLowerCase();
    const recommended = view.scope === 'current' && !query && !view.current.disabled;
    const tree = !recommended && !query;
    view.current.setAttribute('aria-pressed', String(recommended));
    view.global.setAttribute('aria-pressed', String(!recommended));
    const candidates = (entry?.items || []).filter(point => {
        if (query && !knowledgePointMatchesQuery(point, query)) return false;
        return !recommended || (point.curriculum_paths || []).some(path =>
            knowledgePointPathMatchesLocation(path, knowledgePointVersion(), location, entry?.hierarchy));
    });
    const pages = tree ? 1 : Math.max(1, Math.ceil(candidates.length / 6)); view.page = Math.max(0, Math.min(view.page, pages - 1));
    const scrollTop = view.options.scrollTop;
    view.info.replaceChildren(); view.options.replaceChildren();
    view.options.classList.toggle('mb-kp-tree', tree);
    if (entry?.error) view.info.append(knowledgePointNode('span', entry.error), knowledgePointButton('重试', () => loadKnowledgePointCatalog(true).catch(() => {})));
    else view.info.textContent = entry?.promise ? '正在加载知识点目录…' : `${recommended ? '本节关联考点' : query ? '搜索结果' : '全库目录'} · ${candidates.length} 项`;
    const selected = view.kind === 'edit' ? KnowledgePointState.snapshot().map(item => item.code)
        : KnowledgePointState.filter(view.kind).knowledge_point_codes;
    if (tree) renderKnowledgePointTree(view, buildKnowledgePointTree(candidates, knowledgePointVersion(), window.systemMetadata?.curriculum || {}, entry?.hierarchy), selected, location);
    else candidates.slice(view.page * 6, (view.page + 1) * 6).forEach(point => view.options.append(knowledgePointOption(view, point, selected)));
    if (entry?.ready && !candidates.length) view.options.append(knowledgePointNode('span',
        query ? '未找到匹配的知识点。' : recommended ? '本节暂无推荐，可切换全库目录。' : '暂无可选知识点。','mb-kp-info'));
    view.pager.hidden = pages <= 1; view.previous.disabled = view.page === 0; view.next.disabled = view.page === pages - 1;
    view.pageLabel.textContent = `${view.page + 1} / ${pages}`;
    view.options.scrollTop = scrollTop;
    positionKnowledgePointPicker(view);
}
function renderKnowledgePointPicker(kind) {
    const view = knowledgePointViews.get(kind); if (!view?.host.isConnected) return;
    view.selected.replaceChildren(); view.menu.replaceChildren();
    if (kind === 'edit') {
        if (view.aiClassify) view.aiClassify.disabled = Boolean(KnowledgePointState.busy);
        if (view.editorGeneration !== EditorState.generation) {
            view.menuCode = ''; setKnowledgePointPickerOpen(view, false);
            view.editorGeneration = EditorState.generation;
        }
        const labels = KnowledgePointState.snapshot(); labels.forEach(item => { if (item.name) knowledgePointNames.set(item.code,item.name); });
        const accepted = labels;
        accepted.forEach(item => {
            const button = knowledgePointButton(item.name || knowledgePointName(item.code), () => {
                if (KnowledgePointState.busy) return;
                view.menuCode = view.menuCode === item.code ? '' : item.code;
                if (view.menuCode) setKnowledgePointPickerOpen(view, false);
                renderKnowledgePointPicker(kind);
            });
            button.setAttribute('aria-label',(item.name || knowledgePointName(item.code)) + '，' + (item.role === 'auxiliary' ? '辅助涉及' : '主要考查') + '，编辑');
            button.setAttribute('aria-expanded',String(view.menuCode === item.code)); button.disabled = Boolean(KnowledgePointState.busy); view.selected.append(button);
        });
        const menuItem = accepted.find(item => item.code === view.menuCode);
        view.menu.hidden = !menuItem;
        if (menuItem) {
            view.menu.append(knowledgePointNode('span',menuItem.name || knowledgePointName(menuItem.code)));
            const select = document.createElement('select'); select.className = 'glass-select'; select.setAttribute('aria-label','知识点考查作用');
            [['main','主要考查'],['auxiliary','辅助涉及']].forEach(([value,text]) => { const option = knowledgePointNode('option',text); option.value = value; select.append(option); });
            select.value = menuItem.role; select.addEventListener('change', () => { if (!KnowledgePointState.busy) KnowledgePointState.setRole(menuItem.code,select.value); });
            view.menu.append(select, knowledgePointButton('移除', () => { if (!KnowledgePointState.busy) { KnowledgePointState.remove(menuItem.code); view.menuCode = ''; } }),
                knowledgePointButton('完成', () => { view.menuCode = ''; renderKnowledgePointPicker(kind); }));
            const provenance = document.createElement('details'); provenance.className = 'mb-kp-label-details';
            provenance.append(knowledgePointNode('summary','查看来源与依据'));
            const origin = menuItem.origin;
            const research = origin && typeof origin === 'object' && (origin.source === 'ai_research_candidates' || origin.kind === 'reviewed_research_candidate');
            provenance.append(knowledgePointNode('p',research ? 'AI研究标注（已接入，可修改）' : origin === 'manual' ? '手动标注' : origin === 'ai_classification' ? 'AI 自动分类（可修改）' : '已有知识点标注'));
            if (Array.isArray(menuItem.scope)) {
                const scope = menuItem.scope.filter(value => typeof value === 'string' || typeof value === 'number').join('、');
                if (scope) provenance.append(knowledgePointNode('p','范围：' + scope));
            }
            const sourceLabel = new Map([['content','题干'],['analysis','解析'],['answer_markdown','解析'],['review','教师评析'],['review_markdown','教师评析']]).get(menuItem.evidence_source);
            if (typeof menuItem.evidence === 'string' && menuItem.evidence) provenance.append(knowledgePointNode('p',(sourceLabel ? sourceLabel + '原文：' : '原文证据：') + menuItem.evidence));
            if (typeof menuItem.reason === 'string' && menuItem.reason) provenance.append(knowledgePointNode('p','标注理由：' + menuItem.reason));
            view.menu.append(provenance);
        }
        view.createPath.disabled = !currentKnowledgePointLocation('edit').compulsory || !currentKnowledgePointLocation('edit').chapter;
        if (view.createPath.disabled) view.createPath.checked = false;
    } else {
        const f = KnowledgePointState.filter(kind);
        f.knowledge_point_codes.forEach(code => view.selected.append(knowledgePointButton(knowledgePointName(code) + ' ×', () => updateKnowledgePointFilter(kind,
            {knowledge_point_codes: f.knowledge_point_codes.filter(item => item !== code)}))));
        ['knowledge_point_mode','knowledge_point_role'].forEach(key => { view[key].value = f[key]; });
        view.unlabeled.checked = f.knowledge_point_unlabeled;
    }
    view.selected.querySelectorAll('button').forEach(button => { button.dataset.tooltip = button.textContent; });
    if (!view.selected.childNodes.length) view.selected.append(knowledgePointNode('span',
        kind === 'edit' ? '未选择' : KnowledgePointState.filter(kind).knowledge_point_unlabeled ? '未标注' : '不限','mb-kp-info'));
    renderKnowledgePointOptions(view);
}
function renderKnowledgePointViews() {
    knowledgePointViews.forEach((view, kind) => renderKnowledgePointPicker(kind));
    if (typeof window.renderEditorPaperMeta === 'function') window.renderEditorPaperMeta();
    if (typeof window.renderBankKnowledgePointConditions === 'function') window.renderBankKnowledgePointConditions();
}
async function createEditorKnowledgePoint(view) {
    if (view.createButton.disabled || KnowledgePointState.busy) return;
    const name = view.createName.value.trim(); view.createError.textContent = '';
    if (!name) { view.createError.textContent = '请填写知识点名称。'; return; }
    const version = knowledgePointVersion(); const session = EditorState.snapshot();
    const aliases = view.createAliases.value.split(/\r?\n/).map(value => value.trim()).filter(Boolean);
    const existing = (knowledgePointCatalogCache.get(version)?.items || []).find(point =>
        [point.name, ...(point.aliases || [])].some(value => String(value).trim().toLowerCase() === name.toLowerCase()));
    if (existing) { view.createError.textContent = '目录中已存在该名称或别名，请直接选择：' + existing.name; return; }
    const paths = view.createPath.checked ? [{version_code: version, ...currentKnowledgePointLocation('edit')}] : [];
    view.createButton.disabled = true; view.createButton.setAttribute('aria-busy','true');
    try {
        const response = await fetch('/api/knowledge-points', {method:'POST', headers:{'Content-Type':'application/json'},
            body:JSON.stringify({name, aliases, curriculum_paths: paths, expected_version_code: version})});
        const point = await response.json();
        if (!response.ok || !point || typeof point.code !== 'string') throw new Error(typeof point?.detail === 'string' ? point.detail : '新增知识点失败，请检查名称是否重复。');
        knowledgePointCatalogCache.delete(version); knowledgePointNames.set(point.code,point.name);
        if (EditorState.isCurrent(session) && knowledgePointVersion() === version) {
            KnowledgePointState.add({code:point.code,name:point.name}); view.createName.value = ''; view.createAliases.value = '';
        }
        await loadKnowledgePointCatalog(true);
    } catch (error) { if (EditorState.isCurrent(session)) view.createError.textContent = error.message; }
    finally { view.createButton.disabled = false; view.createButton.removeAttribute('aria-busy'); }
}
function renderKnowledgePointBadges(host, value, f = null, compact = false) {
    if (!host) return;
    const labels = KnowledgePointState.normalize(value); labels.forEach(item => { if (item.name) knowledgePointNames.set(item.code,item.name); });
    const filtered = f?.knowledge_point_codes.length ? KnowledgePointState.matching(labels,f) : labels;
    if (!filtered.length) return;
    const container = knowledgePointNode('div', '', 'mb-kp-badges');
    if (f?.knowledge_point_codes.length) container.append(knowledgePointNode('span','命中考点：','mb-kp-info'));
    (compact ? filtered.slice(0,3) : filtered).forEach(item => container.append(knowledgePointNode('span',
        (item.name || knowledgePointName(item.code)) + ' · ' + (item.role === 'auxiliary' ? '辅助' : '主要'),'mb-kp-badge')));
    if (compact && filtered.length > 3) container.append(knowledgePointNode('span',`+${filtered.length - 3}`,'mb-kp-badge'));
    host.append(container);
}
function renderBankKnowledgePointConditions() {
    const host = document.getElementById('bankKnowledgePointConditions'); if (!host) return;
    host.replaceChildren();
    const f = KnowledgePointState.filter('bank');
    f.knowledge_point_codes.forEach(code => host.append(knowledgePointButton(knowledgePointName(code) + ' ×', () =>
        updateKnowledgePointFilter('bank',{knowledge_point_codes:f.knowledge_point_codes.filter(item => item !== code)}))));
    if (f.knowledge_point_unlabeled) host.append(knowledgePointButton('未标注知识点 ×', () => updateKnowledgePointFilter('bank',{knowledge_point_unlabeled:false})));
    if (f.knowledge_point_codes.length) host.append(knowledgePointNode('span',
        (f.knowledge_point_mode === 'all' ? '同时包含全部' : '包含任意一个') + ' · '
        + (f.knowledge_point_role === 'all' ? '含辅助' : '主要考查'),'mb-kp-info'));
    host.hidden = !host.childNodes.length;
}
window.onEditorKnowledgePointChange = () => {
    renderKnowledgePointPicker('edit');
    if (typeof window.renderEditorPaperMeta === 'function') window.renderEditorPaperMeta();
    if (typeof window.refreshEditorFeedback === 'function') window.refreshEditorFeedback();
};
Object.assign(window,{loadKnowledgePointCatalog, mountKnowledgePointPicker, renderKnowledgePointPicker, renderKnowledgePointViews,
    renderKnowledgePointBadges, knowledgePointName, updateKnowledgePointFilter,
    renderBankKnowledgePointConditions,
    hydrateEditorKnowledgePoints(record) { KnowledgePointState.hydrate(record?.knowledge_points || []); },
    getEditorKnowledgePointsSnapshot() { return KnowledgePointState.snapshot(); }});
document.addEventListener('DOMContentLoaded', () => {
    mountKnowledgePointPicker('edit',document.getElementById('editKnowledgePointPicker'));
    mountKnowledgePointPicker('bank',document.getElementById('bankKnowledgePointPicker'));
});
window.addEventListener('pointerdown', event => {
    knowledgePointViews.forEach(view => {
        if (!view.picker.hidden && !view.picker.contains(event.target) && !view.toggle.contains(event.target)) {
            setKnowledgePointPickerOpen(view, false);
        }
    });
}, true);
window.addEventListener('keydown', event => {
    if (event.key !== 'Escape' && event.key !== 'Esc') return;
    const view = [...knowledgePointViews.values()].find(item => !item.picker.hidden);
    if (!view) return;
    event.preventDefault(); event.stopImmediatePropagation();
    setKnowledgePointPickerOpen(view, false); view.toggle.focus({preventScroll: true});
}, true);
const repositionKnowledgePointPickers = () => knowledgePointViews.forEach(positionKnowledgePointPicker);
window.addEventListener('resize', repositionKnowledgePointPickers);
window.addEventListener('scroll', repositionKnowledgePointPickers, true);
window.visualViewport?.addEventListener('resize', repositionKnowledgePointPickers);
window.visualViewport?.addEventListener('scroll', repositionKnowledgePointPickers);


        function initResizers() {
            const workspace = document.getElementById('bankWorkspaceSection');
            const sidebar = document.getElementById('sidebarSection');
            const preview = document.getElementById('previewSection');
            const resizer1 = document.getElementById('resizer-1');
            if (!workspace || !sidebar || !preview || !resizer1) return;

            const minRatio = Number(resizer1.getAttribute('aria-valuemin')) || 34;
            const maxRatio = Number(resizer1.getAttribute('aria-valuemax')) || 72;
            const defaultRatio = 45;
            let isDragging = false;

            function setBankSplitRatio(value, { notify = false } = {}) {
                const ratio = Math.min(maxRatio, Math.max(minRatio, Number(value) || defaultRatio));
                workspace.style.setProperty('--bank-list-track', `${ratio}fr`);
                workspace.style.setProperty('--bank-detail-track', `${100 - ratio}fr`);
                resizer1.setAttribute('aria-valuenow', String(Math.round(ratio)));
                if (notify) window.dispatchEvent(new Event('resize'));
                return ratio;
            }

            function ratioFromPointer(clientX) {
                const listRect = sidebar.getBoundingClientRect();
                const detailRect = preview.getBoundingClientRect();
                const dividerWidth = resizer1.getBoundingClientRect().width;
                const availableWidth = Math.max(1, detailRect.right - listRect.left - dividerWidth);
                const desiredListWidth = clientX - listRect.left - dividerWidth / 2;
                return desiredListWidth / availableWidth * 100;
            }

            function finishDragging(event) {
                if (!isDragging) return;
                isDragging = false;
                resizer1.classList.remove('is-dragging');
                document.body.style.cursor = '';
                document.body.classList.remove('select-none');
                if (event && resizer1.hasPointerCapture && resizer1.hasPointerCapture(event.pointerId)) {
                    resizer1.releasePointerCapture(event.pointerId);
                }
                window.dispatchEvent(new Event('resize'));
            }

            resizer1.addEventListener('pointerdown', event => {
                if (window.matchMedia('(max-width: 960px)').matches) return;
                event.preventDefault();
                isDragging = true;
                resizer1.classList.add('is-dragging');
                document.body.style.cursor = 'col-resize';
                document.body.classList.add('select-none');
                if (resizer1.setPointerCapture) resizer1.setPointerCapture(event.pointerId);
                setBankSplitRatio(ratioFromPointer(event.clientX));
            });

            resizer1.addEventListener('pointermove', event => {
                if (!isDragging) return;
                event.preventDefault();
                setBankSplitRatio(ratioFromPointer(event.clientX));
            });

            resizer1.addEventListener('pointerup', finishDragging);
            resizer1.addEventListener('pointercancel', finishDragging);

            resizer1.addEventListener('keydown', event => {
                if (!['ArrowLeft', 'ArrowRight', 'Home'].includes(event.key)) return;
                event.preventDefault();
                const currentRatio = Number(resizer1.getAttribute('aria-valuenow')) || defaultRatio;
                const nextRatio = event.key === 'Home'
                    ? defaultRatio
                    : currentRatio + (event.key === 'ArrowLeft' ? -2 : 2);
                setBankSplitRatio(nextRatio, { notify: true });
            });

            resizer1.addEventListener('dblclick', () => {
                setBankSplitRatio(defaultRatio, { notify: true });
            });

            window.setBankSplitRatio = setBankSplitRatio;
        }

        // Copy Original LaTeX content to Clipboard
        function copyPaperContent() {
            const text = document.getElementById('editContent').value;
            if (!text || !text.trim()) {
                showToast('题干内容为空，无法复制！', 'error');
                return;
            }
            navigator.clipboard.writeText(text).then(() => {
                const btn = document.getElementById('copyContentBtn');
                const originalHTML = btn.innerHTML;
                btn.innerHTML = `<i class="fa-solid fa-check text-green-500"></i><span class="text-[9px] font-bold text-green-500">已复制</span>`;
                showToast('题干 LaTeX 代码已成功复制！', 'success');
                setTimeout(() => {
                    btn.innerHTML = originalHTML;
                }, 2000);
            }).catch(err => {
                console.error('Failed to copy: ', err);
                showToast('复制失败，请手动选择复制。', 'error');
            });
        }

        function copyPaperAnalysis() {
            const text = document.getElementById('editAnswerMarkdown').value;
            if (!text || !text.trim()) {
                showToast('解析内容为空，无法复制！', 'error');
                return;
            }
            navigator.clipboard.writeText(text).then(() => {
                const btn = document.getElementById('copyAnalysisBtn');
                const originalHTML = btn.innerHTML;
                btn.innerHTML = `<i class="fa-solid fa-check text-green-500"></i><span class="text-[9px] font-bold text-green-500">已复制</span>`;
                showToast('答案解析 LaTeX 代码已成功复制！', 'success');
                setTimeout(() => {
                    btn.innerHTML = originalHTML;
                }, 2000);
            }).catch(err => {
                console.error('Failed to copy: ', err);
                showToast('复制失败，请手动选择复制。', 'error');
            });
        }

        // Save callbacks may arrive after the user has typed more text. Accepting
        // an explicit request snapshot keeps those later edits dirty instead of
        // accidentally treating the current DOM as the server-confirmed state.
        function backupEditorState(id = null, draftId = null, requestSnapshot = null) {
            const snapshot = requestSnapshot || {
                content: document.getElementById('editContent').value,
                answer_markdown: document.getElementById('editAnswerMarkdown').value,
                review: document.getElementById('editReview').value,
                question_type: document.getElementById('editQType').value,
                difficulty: document.getElementById('editDifficulty').value,
                source: document.getElementById('editSource').value,
                category_compulsory: document.getElementById('editCompulsory').value,
                category_chapter: document.getElementById('editChapter').value,
                category_knowledge: document.getElementById('editKnowledge').value,
                knowledge_points: KnowledgePointState.snapshot(),
                related_question_id: document.getElementById('editRelatedQuestion').value,
                image_paths: JSON.stringify(uploadedImages),
                tikz_code: TikzState.contentAssets[0] ? TikzState.contentAssets[0].tikz_code : '',
                tikz_reference_image_path: TikzState.contentAssets[0]
                    ? (TikzState.contentAssets[0].reference_image_path || '')
                    : '',
                content_tikz_assets: JSON.stringify(TikzState.contentAssets),
                answer_tikz_assets: JSON.stringify(TikzState.answerAssets),
                figure_align: FigureLayoutState.align,
                figure_size: FigureLayoutState.size,
                image_layouts: JSON.parse(JSON.stringify(FigureLayoutState.imageLayouts || {})),
                figure_align_custom: FigureLayoutState.customAlign,
                tags: document.getElementById('editTags') ? document.getElementById('editTags').value : ''
            };
            originalQuestionState = {
                id: id,
                draftId: draftId,
                content: snapshot.content,
                answer_markdown: snapshot.answer_markdown,
                review: snapshot.review,
                question_type: snapshot.question_type,
                difficulty: snapshot.difficulty,
                source: snapshot.source,
                category_compulsory: snapshot.category_compulsory,
                category_chapter: snapshot.category_chapter,
                category_knowledge: snapshot.category_knowledge,
                knowledge_points: KnowledgePointState.normalize(snapshot.knowledge_points),
                sub_knowledge: typeof normalizeSubKnowledge === 'function' ? normalizeSubKnowledge(snapshot.sub_knowledge) : (snapshot.sub_knowledge || []),
                sub_knowledge_by_version: requestSnapshot && requestSnapshot.version_code ? {
                    ...(originalQuestionState?.sub_knowledge_by_version || {}),
                    [requestSnapshot.version_code]: snapshot.sub_knowledge || []
                } : (snapshot.sub_knowledge_by_version || {}),
                related_question_id: snapshot.related_question_id || '',
                image_paths: snapshot.image_paths,
                tikz_code: snapshot.tikz_code || '',
                tikz_reference_image_path: snapshot.tikz_reference_image_path || '',
                content_tikz_assets: snapshot.content_tikz_assets || '[]',
                answer_tikz_assets: snapshot.answer_tikz_assets || '[]',
                figure_align: snapshot.figure_align || 'right',
                figure_size: snapshot.figure_size || 'auto',
                image_layouts: snapshot.image_layouts || {},
                figure_align_custom: Boolean(snapshot.figure_align_custom),
                tags: snapshot.tags
            };
            if (typeof refreshEditorFeedback === 'function') refreshEditorFeedback();
        }
        window.backupEditorState = backupEditorState;

        // Association endpoints save independently of the rest of the editor.
        // Advance only this field so concurrent content/answer edits stay dirty.
        function commitEditorRelatedBaseline(session, relatedQuestionId) {
            if (!originalQuestionState || !EditorState.isCurrent(session)
                    || originalQuestionState.id !== session.questionId) {
                return false;
            }
            originalQuestionState.related_question_id = String(relatedQuestionId || '');
            return true;
        }

        function commitEditorFigureLayoutBaseline(
            questionId,
            figureAlign,
            figureSize,
            figureAlignCustom = true
        ) {
            const normalizedId = Number(questionId);
            if (!originalQuestionState || !window.EditorState
                    || EditorState.questionId !== normalizedId
                    || Number(originalQuestionState.id) !== normalizedId) {
                return false;
            }
            if (!['right', 'bottom_left', 'center', 'bottom_right'].includes(figureAlign)) return false;
            if (!['auto', 'small', 'medium', 'large'].includes(figureSize)) return false;
            originalQuestionState.figure_align = figureAlign;
            originalQuestionState.figure_size = figureSize;
            originalQuestionState.figure_align_custom = Boolean(figureAlignCustom);
            return true;
        }
        window.commitEditorFigureLayoutBaseline = commitEditorFigureLayoutBaseline;

        function reconcileEditorFigureLayout(questionId, confirmed, requested, succeeded) {
            const normalizedId = Number(questionId);
            if (!originalQuestionState || !window.EditorState || !window.FigureLayoutState
                    || EditorState.questionId !== normalizedId
                    || Number(originalQuestionState.id) !== normalizedId
                    || typeof FigureLayoutState.snapshot !== 'function') {
                return false;
            }
            const validAlign = value => ['right', 'bottom_left', 'center', 'bottom_right'].includes(value);
            const validSize = value => ['auto', 'small', 'medium', 'large'].includes(value);
            const confirmedAlign = confirmed && confirmed.figure_align;
            const confirmedSize = confirmed && confirmed.figure_size;
            const confirmedCustom = Boolean(confirmed && confirmed.figure_align_custom);
            const requestedAlign = requested && requested.figure_align;
            const requestedSize = requested && requested.figure_size;
            const requestedCustom = Boolean(requested && requested.figure_align_custom);
            if (!validAlign(confirmedAlign) || !validSize(confirmedSize)
                    || !validAlign(requestedAlign) || !validSize(requestedSize)) {
                return false;
            }

            const current = FigureLayoutState.snapshot();
            const baselineAlign = originalQuestionState.figure_align || 'right';
            const baselineSize = originalQuestionState.figure_size || 'auto';
            const baselineCustom = Boolean(originalQuestionState.figure_align_custom);
            const wasClean = current.figure_align === baselineAlign
                && current.figure_size === baselineSize
                && Boolean(current.figure_align_custom) === baselineCustom;
            const matchesRequested = current.figure_align === requestedAlign
                && current.figure_size === requestedSize
                && Boolean(current.figure_align_custom) === requestedCustom;

            if (succeeded) {
                originalQuestionState.figure_align = confirmedAlign;
                originalQuestionState.figure_size = confirmedSize;
                originalQuestionState.figure_align_custom = confirmedCustom;
                if (wasClean || matchesRequested) {
                    FigureLayoutState.setAlign(confirmedAlign);
                    FigureLayoutState.setSize(confirmedSize);
                    FigureLayoutState.setCustomAlign(confirmedCustom);
                }
            } else if (matchesRequested) {
                FigureLayoutState.setAlign(baselineAlign);
                FigureLayoutState.setSize(baselineSize);
                FigureLayoutState.setCustomAlign(baselineCustom);
            }
            return true;
        }
        window.reconcileEditorFigureLayout = reconcileEditorFigureLayout;

        function editorMatchesBackupSnapshot(snapshot) {
            if (!snapshot) return false;
            const currentContent = document.getElementById('editContent').value;
            const currentAnswer = document.getElementById('editAnswerMarkdown').value;
            const currentReview = document.getElementById('editReview').value;
            const currentType = document.getElementById('editQType').value;
            const currentDifficulty = document.getElementById('editDifficulty').value;
            const currentSource = document.getElementById('editSource').value;
            const currentComp = document.getElementById('editCompulsory').value;
            const currentChap = document.getElementById('editChapter').value;
            const currentKnow = document.getElementById('editKnowledge').value;
            const currentRelatedQuestionId = document.getElementById('editRelatedQuestion').value;
            const currentImages = JSON.stringify(uploadedImages);
            const currentTikzCode = TikzState.contentAssets[0]
                ? TikzState.contentAssets[0].tikz_code
                : '';
            const currentTikzReferencePath = TikzState.contentAssets[0]
                ? (TikzState.contentAssets[0].reference_image_path || '')
                : '';
            const currentContentTikzAssets = JSON.stringify(TikzState.contentAssets);
            const currentAnswerTikzAssets = JSON.stringify(TikzState.answerAssets);
            const currentFigureAlign = FigureLayoutState.align;
            const currentFigureSize = FigureLayoutState.size;
            const currentFigureAlignCustom = FigureLayoutState.customAlign;
            const currentTags = document.getElementById('editTags') ? document.getElementById('editTags').value : '';

            return currentContent === snapshot.content &&
                   currentAnswer === snapshot.answer_markdown &&
                   currentReview === snapshot.review &&
                   currentType === snapshot.question_type &&
                   currentDifficulty === snapshot.difficulty &&
                   currentSource === snapshot.source &&
                   currentComp === snapshot.category_compulsory &&
                   currentChap === snapshot.category_chapter &&
                   currentKnow === snapshot.category_knowledge &&
                   KnowledgePointState.signature(KnowledgePointState.snapshot()) === KnowledgePointState.signature(snapshot.knowledge_points) &&
                   (typeof subKnowledgeSignature !== 'function' || subKnowledgeSignature(getEditorSubKnowledge()) === subKnowledgeSignature(snapshot.sub_knowledge)) &&
                   (typeof subKnowledgeVersionsSignature !== 'function' || !snapshot.sub_knowledge_by_version || subKnowledgeVersionsSignature(editorSubKnowledgeVersionSnapshot()) === subKnowledgeVersionsSignature(snapshot.sub_knowledge_by_version)) &&
                   currentRelatedQuestionId === (snapshot.related_question_id || '') &&
                   currentImages === snapshot.image_paths &&
                   currentTikzCode === (snapshot.tikz_code || '') &&
                   currentTikzReferencePath === (snapshot.tikz_reference_image_path || '') &&
                   currentContentTikzAssets === (snapshot.content_tikz_assets || '[]') &&
                   currentAnswerTikzAssets === (snapshot.answer_tikz_assets || '[]') &&
                   currentFigureAlign === (snapshot.figure_align || 'right') &&
                   JSON.stringify(FigureLayoutState.imageLayouts || {}) === JSON.stringify(snapshot.image_layouts || {}) &&
                   currentFigureSize === (snapshot.figure_size || 'auto') &&
                   currentFigureAlignCustom === Boolean(snapshot.figure_align_custom) &&
                   currentTags === snapshot.tags;
        }
        window.editorMatchesBackupSnapshot = editorMatchesBackupSnapshot;

        // Helper to check if the current question has been modified from its original loaded state
        function isEditorModified() {
            if (!originalQuestionState) return false;
            return Boolean(originalQuestionState.restoredRevision) || !editorMatchesBackupSnapshot(originalQuestionState);
        }
        window.isEditorModified = isEditorModified;

        // Custom Premium Confirmation Modal for Unsaved Changes (3 Options)
        function showUnsavedChangesModal() {
            return new Promise((resolve) => {
                const modalDiv = document.createElement('div');
                modalDiv.className = "fixed inset-0 bg-slate-900/60 backdrop-blur-sm z-50 flex items-center justify-center select-none";
                modalDiv.setAttribute('role', 'dialog');
                modalDiv.setAttribute('aria-modal', 'true');
                modalDiv.setAttribute('aria-labelledby', 'unsavedChangesModalTitle');
                modalDiv.innerHTML = `
                    <div class="bg-white rounded-2xl w-full max-w-sm shadow-2xl p-6 space-y-4 transform scale-100 transition-all border border-slate-100">
                        <div class="flex items-center space-x-2 pb-2 border-b">
                            <i class="fa-solid fa-circle-question text-brand-600 text-base animate-pulse"></i>
                            <h3 id="unsavedChangesModalTitle" class="font-bold text-sm text-slate-800">当前编辑内容有未保存的修改</h3>
                        </div>
                        <p class="text-xs text-slate-500 leading-relaxed">
                            您刚才编辑的题目尚未存入正式题库。请选择您希望如何处理这些修改？
                        </p>
                        <div class="flex flex-col space-y-2 pt-2">
                            <button id="saveToBankBtn" type="button" class="w-full px-4 py-2 bg-brand-600/80 hover:bg-brand-600 text-white rounded-xl font-semibold transition-all text-xs flex items-center justify-center space-x-1.5 backdrop-blur-sm border border-brand-500/20 shadow-sm">
                                <i class="fa-solid fa-cloud-arrow-up"></i>
                                <span>存入本地库 (正式题库)</span>
                            </button>
                            <button id="saveToDraftsBtn" type="button" class="w-full px-4 py-2 bg-emerald-50 hover:bg-emerald-100 text-emerald-700 rounded-xl font-semibold transition-all text-xs flex items-center justify-center space-x-1.5 active:scale-[0.98]">
                                <i class="fa-solid fa-box-archive"></i>
                                <span>暂存至草稿箱</span>
                            </button>
                            <button id="discardBtn" type="button" class="w-full px-4 py-2 bg-slate-100 hover:bg-slate-200 text-slate-700 rounded-xl font-semibold transition-all text-xs flex items-center justify-center space-x-1.5 active:scale-[0.98]">
                                <i class="fa-solid fa-trash-can"></i>
                                <span>直接离开 (不保存)</span>
                            </button>
                        </div>
                        <div class="flex justify-end pt-2 border-t">
                            <button id="cancelBtn" type="button" class="px-4 py-1.5 border border-slate-300 rounded-xl text-slate-600 hover:bg-slate-50 transition-all text-[10px] font-medium">
                                返回编辑
                            </button>
                        </div>
                    </div>
                `;
                document.body.appendChild(modalDiv);

                const finish = (result) => {
                    window.MathBankModal.close(modalDiv);
                    if (modalDiv.isConnected) modalDiv.remove();
                    resolve(result);
                };
                window.MathBankModal.open(modalDiv, { onEscape: () => finish('cancel') });

                document.getElementById('saveToBankBtn').onclick = () => {
                    finish('bank');
                };

                document.getElementById('saveToDraftsBtn').onclick = () => {
                    finish('drafts');
                };

                document.getElementById('discardBtn').onclick = () => {
                    finish('discard');
                };

                document.getElementById('cancelBtn').onclick = () => {
                    finish('cancel');
                };
            });
        }

        // Custom Premium Confirmation Modal for Missing School Phase (Compulsory)
        function showMissingCompulsoryModal() {
            return new Promise((resolve) => {
                const modalDiv = document.createElement('div');
                modalDiv.className = "fixed inset-0 bg-slate-900/60 backdrop-blur-sm z-50 flex items-center justify-center select-none opacity-0 transition-opacity duration-300";
                modalDiv.setAttribute('role', 'dialog');
                modalDiv.setAttribute('aria-modal', 'true');
                modalDiv.setAttribute('aria-labelledby', 'missingClassificationModalTitle');
                modalDiv.innerHTML = `
                    <div class="bg-white rounded-2xl w-full max-w-md shadow-2xl p-6 space-y-4 transform scale-95 transition-all duration-300 border border-slate-100/55">
                        <div class="flex items-center space-x-2.5 pb-2.5 border-b border-slate-100">
                            <div class="w-8 h-8 rounded-xl bg-brand-50 flex items-center justify-center">
                                <i class="fa-solid fa-wand-magic-sparkles text-brand-600 text-sm animate-pulse"></i>
                            </div>
                            <div>
                                <h3 id="missingClassificationModalTitle" class="font-bold text-sm text-slate-800">题目分类信息不完整</h3>
                                <p class="text-[10px] text-slate-400">MATHBANK 教研分类指引</p>
                            </div>
                        </div>
                        <p class="text-xs text-slate-500 leading-relaxed">
                            为了确保题目能够被精准定位和检索，每道题都需要分配<strong>学段（如：必修一）</strong>与<strong>章节</strong>。您可以选择：
                        </p>
                        <div class="flex flex-col space-y-2 pt-1">
                            <button id="manualCompulsoryBtn" type="button" class="w-full px-4 py-2.5 bg-slate-50 hover:bg-slate-100 active:scale-[0.99] text-slate-700 rounded-xl font-semibold transition-all text-xs flex items-center justify-center space-x-2 border border-slate-200/50">
                                <i class="fa-solid fa-pen-to-square text-slate-500"></i>
                                <span>手动选择 / 输入教材定位</span>
                            </button>
                            <button id="autoSaveClassifyBtn" type="button" class="w-full px-4 py-2.5 bg-indigo-600 hover:bg-indigo-500 active:scale-[0.99] text-white rounded-xl font-bold transition-all text-xs flex items-center justify-center space-x-2 shadow-sm">
                                <i class="fa-solid fa-wand-magic-sparkles"></i>
                                <span>交给系统自动分析并定位</span>
                            </button>
                        </div>
                        <div class="flex justify-end pt-2 border-t border-slate-100">
                            <button id="cancelCompulsoryBtn" type="button" class="px-4 py-2 border border-slate-200 rounded-xl text-slate-500 hover:bg-slate-50 transition-all text-[11px] font-medium active:scale-[0.98]">
                                取消保存
                            </button>
                        </div>
                    </div>
                `;
                document.body.appendChild(modalDiv);

                // Add fade-in transition
                setTimeout(() => {
                    modalDiv.classList.remove('opacity-0');
                    modalDiv.querySelector('div').classList.remove('scale-95');
                    modalDiv.querySelector('div').classList.add('scale-100');
                }, 50);

                const closeModal = (result) => {
                    window.MathBankModal.close(modalDiv);
                    modalDiv.classList.add('opacity-0');
                    modalDiv.querySelector('div').classList.remove('scale-100');
                    modalDiv.querySelector('div').classList.add('scale-95');
                    setTimeout(() => {
                        document.body.removeChild(modalDiv);
                        resolve(result);
                    }, 300);
                };
                window.MathBankModal.open(modalDiv, { onEscape: () => closeModal('cancel') });

                document.getElementById('manualCompulsoryBtn').onclick = () => closeModal('manual');
                document.getElementById('autoSaveClassifyBtn').onclick = () => closeModal('ai');
                document.getElementById('cancelCompulsoryBtn').onclick = () => closeModal('cancel');
            });
        }

        // Check if editor has unsaved changes, show modal if needed, then run callback
        async function checkAndSwitch(actionCallback) {
            if (window.isQuestionSaveInFlight && window.isQuestionSaveInFlight()) {
                showToast('题目正在保存，请等待完成后再切换', 'info');
                return;
            }
            if (isEditorModified()) {
                const choice = await showUnsavedChangesModal();
                
                if (choice === 'bank') {
                    // Try to save to SQLite database
                    const saveSuccess = await saveQuestion();
                    if (saveSuccess) {
                        actionCallback();
                    }
                } else if (choice === 'drafts') {
                    // Save to Drafts Box in LocalStorage
                    saveCurrentToDrafts();
                    actionCallback();
                } else if (choice === 'discard') {
                    // Directly leave
                    actionCallback();
                } else {
                    // 'cancel' -> do nothing!
                }
            } else {
                actionCallback();
            }
        }


        // Each open history panel owns its requests and the exact editor session
        // it can act on. Closing or changing revisions invalidates old buttons too.
        let editorHistoryView = null;

        function closeEditorHistory() {
            if (!editorHistoryView) return;
            editorHistoryView.controller.abort();
            editorHistoryView = null;
            document.getElementById('editorHistory').classList.add('hidden');
            document.getElementById('editorHistoryToggle').setAttribute('aria-expanded', 'false');
            document.getElementById('editorHistoryList').textContent = '';
            document.getElementById('editorHistoryMore').onclick = null;
        }

        function refreshEditorRevisionTools() {
            const tools = document.getElementById('editorRevisionTools');
            if (!tools) return;
            if (editorHistoryView && !EditorState.isCurrent(editorHistoryView.session)) closeEditorHistory();
            tools.classList.toggle('hidden', !EditorState.questionId);
            const toggle = document.getElementById('editorHistoryToggle');
            toggle.textContent = EditorState.revision ? `历史版本 · 当前编辑基于 v${EditorState.revision}` : '历史版本';
            toggle.disabled = questionDetailLoading || Boolean(saveQuestionInFlight);
            const warning = EditorState.revisionConflict ? '版本冲突：原题已被修改，本次没有写入。'
                : EditorState.questionId && !EditorState.revision ? '缺少编辑版本号，不能直接覆盖原题。' : '';
            const notice = document.getElementById('editorRevisionNotice');
            notice.classList.toggle('hidden', !warning);
            notice.textContent = warning ? `${warning}请暂存草稿，再从题库重新打开原题，核对后手动合并。` : '';
            document.getElementById('editorRevisionDraft').classList.toggle('hidden', !warning);
        }

        function loadEditorHistoryContent(view, record) {
            if (view !== editorHistoryView || !EditorState.isCurrent(view.session) || questionDetailLoading
                    || blockEditorSessionChangeWhileSaving() || !originalQuestionState) return;
            if (!EditorState.revision || EditorState.revisionConflict) {
                showToast('请先暂存草稿，重新打开原题再载入历史版本。', 'warning');
                return;
            }
            if (isEditorModified() && !confirm('载入将替换尚未保存的题干、解析、评析和配图。要继续吗？')) return;
            closeEditorHistory();
            EditorState.beginTransition();
            clearContentOcrPreview();
            clearOcrPreview();
            // Keep the current PUT identity, classification, associations and saved
            // baseline, even when this revision differs only in its metadata.
            originalQuestionState.restoredRevision = record.revision;
            hydrateEditorQuestionContent(record.question);
            switchQuestionEditorPanel('content');
            switchContentTab('manual');
            window.updateContentPreview();
            window.updateAnswerPreview();
            window.updateReviewPreview();
            refreshEditorFeedback();
            document.getElementById('editContent').focus();
            showToast(`已载入 v${record.revision} 的内容，尚未保存。请核对后手动保存。`, 'info');
        }

        function editorHistoryRow(view, record) {
            const details = document.createElement('details');
            const summary = document.createElement('summary');
            summary.className = 'min-h-[44px] cursor-pointer py-3 font-semibold';
            summary.textContent = `v${record.revision} · ${new Date(record.created_at).toLocaleString()} 存档`;
            details.append(summary);
            details.addEventListener('toggle', () => {
                if (!details.open || details.childElementCount > 1) return;
                const question = record.question;
                const source = document.createElement('p');
                source.className = 'text-xs break-words py-2';
                source.textContent = `存档时来源：${question.source || '未填写'}（载入内容不会改动当前来源）`;
                details.append(source);
                for (const [field, label] of [['content', '题干'], ['answer_markdown', '答案解析'], ['review', '教师评析']]) {
                    const heading = document.createElement('strong');
                    heading.textContent = label;
                    const preview = document.createElement('div');
                    preview.className = 'py-2 overflow-x-auto break-words';
                    details.append(heading, preview);
                    if (field === 'answer_markdown') window.renderReadOnlyQuestionAnswer(preview, question);
                    else renderQuestionPreviewContent(preview, question[field], {imageLayouts: question.image_layouts});
                    if (!preview.hasChildNodes()) preview.textContent = '无';
                }
                const load = document.createElement('button');
                load.type = 'button';
                load.className = 'glass-btn min-h-[44px] rounded-xl px-3';
                load.textContent = `载入 v${record.revision} 内容到编辑器`;
                load.onclick = () => loadEditorHistoryContent(view, record);
                details.append(load);
            });
            return details;
        }

        async function fetchEditorHistory(view, before = null) {
            const current = () => view === editorHistoryView && EditorState.isCurrent(view.session);
            if (!current() || view.busy) return;
            view.busy = true;
            const status = document.getElementById('editorHistoryStatus');
            const more = document.getElementById('editorHistoryMore');
            const list = document.getElementById('editorHistoryList');
            status.textContent = '正在读取历史版本…';
            more.disabled = true;
            more.setAttribute('aria-busy', 'true');
            more.classList.toggle('hidden', !before);
            try {
                const suffix = before ? `?before_revision=${before}` : '';
                const response = await fetch(`/api/questions/${view.session.questionId}/history${suffix}`, {
                    signal: view.controller.signal
                });
                if (!response.ok) throw new Error();
                const payload = await response.json();
                if (!current()) return;
                if (payload.status !== 'success' || !Array.isArray(payload.data)) throw new Error();
                let cursor = before;
                const rows = payload.data.map(record => {
                    if (!Number.isSafeInteger(record.revision) || record.revision <= 0
                            || (cursor && record.revision >= cursor) || record.question?.id !== view.session.questionId
                            || typeof record.question.content !== 'string') throw new Error();
                    cursor = record.revision;
                    return editorHistoryRow(view, record);
                });
                list.append(...rows);
                status.textContent = list.childElementCount ? `已显示 ${list.childElementCount} 个历史版本，展开可查看内容。` : '暂无历史版本。';
                more.classList.toggle('hidden', !(rows.length && payload.has_more));
                more.textContent = '加载更早版本';
                more.onclick = () => fetchEditorHistory(view, cursor);
            } catch (_) {
                if (!current()) return;
                status.textContent = '历史版本读取失败，当前编辑未改变。';
                more.textContent = '重试';
                more.classList.remove('hidden');
                more.onclick = () => fetchEditorHistory(view, before);
            } finally {
                if (current()) {
                    view.busy = false;
                    more.disabled = false;
                    more.setAttribute('aria-busy', 'false');
                }
            }
        }

        function toggleEditorHistory() {
            if (editorHistoryView) return closeEditorHistory();
            if (!EditorState.questionId || questionDetailLoading || blockEditorSessionChangeWhileSaving()) return;
            editorHistoryView = {session: EditorState.snapshot(), controller: new AbortController()};
            document.getElementById('editorHistory').classList.remove('hidden');
            document.getElementById('editorHistoryToggle').setAttribute('aria-expanded', 'true');
            return fetchEditorHistory(editorHistoryView);
        }

        function refreshEditorFeedback() {
            refreshEditorRevisionTools();
            const status = document.getElementById('editorSaveStatus');
            const hint = document.getElementById('editorValidationHint');
            if (!status || !hint) return;
            const missing = [];
            const modal = document.getElementById('editorSection');
            [['editContent', '题干'], ['editCompulsory', '学段'], ['editChapter', '章节']].forEach(([id, label]) => {
                const input = document.getElementById(id);
                if (!input) return;
                const empty = !input.value.trim();
                if (empty) missing.push(label);
                input.setAttribute('aria-invalid', empty && modal.dataset.validationAttempted === 'true' ? 'true' : 'false');
            });
            status.textContent = typeof isQuestionSaveInFlight === 'function' && isQuestionSaveInFlight()
                ? '正在保存…' : EditorState.revisionConflict ? '版本冲突 · 本次未写入'
                : isEditorModified() ? '有未保存的修改' : EditorState.draftId ? '已暂存至草稿箱'
                : EditorState.questionId ? '已保存' : '新题目 · 尚未入库';
            hint.textContent = missing.length ? `保存前请补充：${missing.join('、')}。带 * 的项目为必填项。` : '必填信息已齐全，可以保存。';
            hint.classList.toggle('is-complete', missing.length === 0);
        }
        window.refreshEditorFeedback = refreshEditorFeedback;
