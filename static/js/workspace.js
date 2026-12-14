(function () {
    'use strict';

    const workspaceIds = ['dashboard', 'bank', 'import', 'paper', 'records', 'qa'];

    function bindHeaderDisclosure(prefix) {
        const container = document.getElementById(prefix + 'DropdownContainer');
        const trigger = document.getElementById(prefix + 'DropdownBtn');
        const options = document.getElementById(prefix + 'DropdownMenu');
        const arrow = document.getElementById(prefix + 'DropdownArrow');
        if (!container || !trigger || !options) return;

        function setOpen(open) {
            options.hidden = !open;
            trigger.setAttribute('aria-expanded', String(open));
            arrow?.classList.toggle('rotate-180', open);
        }

        function closeAndReturnFocus() {
            trigger.focus();
            setOpen(false);
        }

        trigger.addEventListener('click', () => setOpen(options.hidden));
        options.addEventListener('click', event => {
            if (event.target.closest('button')) closeAndReturnFocus();
        });
        container.addEventListener('keydown', event => {
            if (event.key === 'Escape' && !options.hidden) {
                event.preventDefault();
                closeAndReturnFocus();
            }
        });
        container.addEventListener('focusout', event => {
            if (event.relatedTarget && !container.contains(event.relatedTarget)) setOpen(false);
        });
        document.addEventListener('click', event => {
            if (!container.contains(event.target) && !options.hidden) {
                if (options.contains(document.activeElement)) closeAndReturnFocus();
                else setOpen(false);
            }
        });
    }

    bindHeaderDisclosure('workspace');
    bindHeaderDisclosure('theme');

    function updateNavigation(workspaceId, workspaceName) {
        document.querySelectorAll('[data-app-nav-target]').forEach(button => {
            if (button.dataset.appNavTarget === workspaceId) {
                button.setAttribute('aria-current', 'page');
            } else {
                button.removeAttribute('aria-current');
            }
        });
        const heading = document.getElementById('workspaceHeading');
        if (heading) heading.textContent = document.querySelector('[data-app-nav-target][aria-current="page"] span')?.textContent || workspaceName;
        const title = document.getElementById('currentWorkspaceName');
        if (title) title.textContent = workspaceName;

        for (const id of workspaceIds) {
            document.getElementById(`ws-check-${id}`)?.classList.toggle('hidden', id !== workspaceId);
            const button = document.getElementById(`ws-btn-${id}`);
            button?.classList.toggle('font-medium', id === workspaceId);
            if (id === workspaceId) button?.setAttribute('aria-current', 'page');
            else button?.removeAttribute('aria-current');
        }
    }

    window.selectWorkspace = function (workspaceId, workspaceName) {
        if (workspaceId === 'qa' && window.__qaEnabled === false) return;

        document.documentElement.classList.remove('init-ws-dashboard', 'init-ws-paper');
        const previousWorkspace = document.body.dataset.workspace || 'dashboard';
        if (workspaceId !== previousWorkspace) {
            if (previousWorkspace === 'bank') window.closeBankFilterPopover?.(false);
            if (previousWorkspace === 'paper') window.closePaperFilterPopover?.(false);
            if (workspaceId === 'import') {
                const section = document.getElementById('importWorkspaceSection');
                if (section) section.dataset.returnNavTarget = previousWorkspace;
            }
        }

        updateNavigation(workspaceId, workspaceName);
        document.body.dataset.workspace = workspaceId;
        try {
            localStorage.setItem('mathbank_active_workspace', workspaceId);
            if (window.__serverInstanceId) {
                localStorage.setItem('mathbank_server_instance_id', window.__serverInstanceId);
            }
        } catch (error) {
            // Navigation also works when the browser blocks local storage.
        }

        const target = workspaceIds.includes(workspaceId) ? workspaceId : 'bank';
        if (target === 'bank') window.closeBankDetail?.();
        for (const id of workspaceIds) {
            document.getElementById(`${id}WorkspaceSection`)?.classList.toggle('hidden', id !== target);
        }
        if (target === 'dashboard') window.loadDashboardData?.();
        if (target === 'paper') window.renderPaperWorkspace?.();
    };

    // Place the import center beside the other workspaces in the shared shell.
    const mainWorkspaceContainer = document.querySelector('#appContentShell > main');
    const importWorkspaceSection = document.getElementById('importWorkspaceSection');
    const paperWorkspaceSection = document.getElementById('paperWorkspaceSection');
    if (mainWorkspaceContainer && importWorkspaceSection && paperWorkspaceSection
        && importWorkspaceSection.parentElement !== mainWorkspaceContainer) {
        mainWorkspaceContainer.insertBefore(importWorkspaceSection, paperWorkspaceSection);
    }

    // The wizard is a temporary page over the workspace: never navigate away
    // from unsaved editor/import state, nor persist any form data in the browser.
    function bindTeacherSetup() {
        const el = id => document.getElementById(id);
        const dialog = el('teacherSetup');
        const open = el('teacherSetupOpen');
        if (!dialog || !open || !window.MathBankModal) return;
        const title = el('setupTitle'), error = el('setupError'), books = el('setupBooks');
        const back = el('setupBack'), next = el('setupNext'), skip = el('setupSkip');
        const provider = el('setupProvider'), key = el('setupKey');
        const panels = [el('setupBookStep'), el('setupAiStep'), el('setupReviewStep')];
        const steps = Array.from(dialog.querySelectorAll('.setup-steps li'));
        const dismissed = 'mathbank_teacher_setup_dismissed';
        let config, step, version, loading, saving = false, sequence = 0;
        const selected = () => config.providers.find(item => item.code === provider.value);
        const changed = () => version !== config.version;
        const interrupted = () => window.isEditorModified?.() || window.isQuestionSaveInFlight?.()
            || window.currentPdfTaskId || window.MathBankDocumentQueue?.active?.()
            || (typeof parsedQuestionsData !== 'undefined' && parsedQuestionsData.length > 0);

        function message(text) {
            error.textContent = text;
            error.hidden = !text;
            if (text) error.scrollIntoView({block: 'nearest'});
        }

        function close() {
            if (saving) return;
            ++sequence;
            loading?.abort();
            key.value = '';
            config = null;
            try { localStorage.setItem(dismissed, '1'); } catch (_) { /* Optional preference. */ }
            dialog.hidden = true;
            el('appNavigation').inert = false;
            window.MathBankModal.close(dialog);
        }

        function display(index) {
            step = index;
            message('');
            panels.forEach((panel, i) => { panel.hidden = i !== step; });
            steps.forEach((item, i) => {
                if (i === step) item.setAttribute('aria-current', 'step');
                else item.removeAttribute('aria-current');
                item.classList.toggle('done', i < step);
            });
            title.textContent = ['您使用哪套数学教材？', '要使用 AI 助手吗？', '请核对您的选择'][step];
            back.hidden = step === 0;
            next.hidden = false;
            next.textContent = step === 2 ? '保存并进入工作台' : '下一步';
            if (step === 2) {
                const model = selected();
                el('setupReviewBook').textContent = config.curriculums.find(item => item.code === version).name;
                el('setupReviewAi').textContent = model ? `${model.name} · ${model.model}` : provider.selectedOptions[0].textContent;
                el('setupChangeNote').textContent = !changed() ? '保留当前教材目录。' :
                    (config.custom_curriculum ? '注意：切换后将用标准目录替换当前自定义目录。请先备份，或返回保留当前版本。' : '')
                    + (config.has_questions ? '切换后按新教材显示题目，原版定位会保留，部分题目可能需要重新核对章节。' : '将使用所选教材的标准章节目录。');
                el('setupReplaceWarning').hidden = !(changed() && config.custom_curriculum);
                el('setupReplace').checked = false;
                el('setupAiNote').textContent = model ? '识图、拆卷、解题、分类和绘图将统一使用所选模型。保存不会调用 AI 或验证余额。' : '不会更改已有模型或密钥。';
            }
            dialog.scrollTop = 0;
            title.focus({preventScroll: true});
        }

        function updateProvider() {
            key.value = '';
            message('');
            const model = selected();
            el('setupCredentials').hidden = !model;
            el('setupKeepTip').hidden = Boolean(model);
            el('setupHelp').open = false;
            if (!model) return;
            el('setupModel').textContent = `已为您选好模型：${model.model}。需要分别指定模型时，可稍后打开系统设置。`;
            key.placeholder = model.configured ? '已配置，留空即可继续使用' : '在这里粘贴密钥';
            key.required = !model.configured;
            el('setupKeyHelp').textContent = model.configured ? '已有密钥不会显示。只有需要更换时才填写。' : '密钥由服务平台提供，保存在运行题库的电脑上。';
            const link = el('setupLink');
            link.href = model.url;
            link.textContent = `前往${model.name}获取密钥 ↗`;
        }

        function populate(data) {
            config = data;
            version = data.version;
            books.replaceChildren();
            data.curriculums.forEach(({code, name}) => {
                const label = document.createElement('label');
                const radio = document.createElement('input');
                radio.type = 'radio'; radio.name = 'setupBook'; radio.value = code;
                radio.checked = version === code;
                label.classList.toggle('selected', radio.checked);
                radio.onchange = () => {
                    version = code;
                    for (const row of books.children) row.classList.toggle('selected', row === label);
                };
                label.append(radio, name);
                books.append(label);
            });
            const current = data.curriculums.find(item => item.code === version);
            el('setupBookTip').textContent = `当前：${current.name}${data.custom_curriculum ? '（自定义目录）' : ''}。不确定时可先保留，以后再改。`;
            provider.replaceChildren(new Option(data.has_ai ? '保留现有 AI 设置' : '暂不使用 AI', 'keep'));
            data.providers.forEach(item => provider.add(new Option(item.name + (item.configured ? '（已配置）' : ''), item.code)));
            el('setupKeepTip').textContent = data.has_ai ? '已检测到本机配置。无需重新填写密钥。' : '没有密钥也没关系，直接点「下一步」即可。';
            updateProvider();
            display(0);
        }

        function showPage() {
            if (!dialog.hidden) return;
            dialog.hidden = false;
            el('appNavigation').inert = true;
            window.MathBankModal.open(dialog, {onEscape: close, returnFocus: () => open});
        }

        async function start(automatic) {
            if (saving) return;
            const request = ++sequence;
            loading?.abort();
            const controller = new AbortController();
            loading = controller;
            const timeout = setTimeout(() => controller.abort(), MathBankTimeouts.LOCAL_PROBE_MS);
            if (!automatic) {
                showPage();
                key.value = '';
                panels.forEach(panel => { panel.hidden = true; });
                next.hidden = back.hidden = true;
                title.textContent = '正在读取设置…';
                message('');
            }
            try {
                const response = await fetch('/api/setup', {signal: controller.signal, cache: 'no-store'});
                if (!response.ok) throw new Error();
                const data = await response.json();
                if (request !== sequence) return;
                if (automatic && (data.completed || data.has_ai || data.has_questions || data.version !== 'A'
                        || data.custom_curriculum || document.body.dataset.workspace !== 'dashboard'
                        || document.querySelector('[aria-modal="true"][aria-hidden="false"]') || interrupted())) return;
                if (!Array.isArray(data.curriculums) || !data.curriculums.some(item => item.code === data.version)
                        || !Array.isArray(data.providers) || !data.revision) throw new Error();
                showPage();
                populate(data);
            } catch (_) {
                if (request !== sequence || dialog.hidden) return;
                step = -1;
                title.textContent = '暂时无法读取设置';
                next.hidden = false;
                next.textContent = '重新读取';
                message('请检查题库是否正常运行。也可以先进入工作台，稍后再设置。');
            } finally { clearTimeout(timeout); }
        }

        async function save() {
            if (changed() && interrupted()) {
                message('请先保存正在编辑的题目、处理完导入题卡，再切换教材。也可返回保留当前教材。');
                return;
            }
            if (changed() && config.custom_curriculum && !el('setupReplace').checked) {
                message('请先备份并确认切换，或返回保留原来的教材版本。');
                el('setupReplace').focus();
                return;
            }
            saving = true;
            next.disabled = back.disabled = skip.disabled = true;
            dialog.setAttribute('aria-busy', 'true');
            next.textContent = '正在保存…';
            message('');
            const controller = new AbortController();
            const timeout = setTimeout(() => controller.abort(), MathBankTimeouts.QUERY_MS);
            let success = false;
            try {
                const response = await fetch('/api/setup', {
                    method: 'POST', signal: controller.signal, headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({version, revision: config.revision, provider: provider.value,
                        key: selected() ? key.value.trim() : ''})
                });
                const result = await response.json();
                if (!response.ok || result.status !== 'success') {
                    if (response.status === 409 || response.status >= 500) step = -1;
                    message(result.message || '未能保存。请返回检查所选教材和密钥。');
                    return;
                }
                success = true;
            } catch (_) {
                step = -1;
                message('未能确认保存结果。请重新读取本机设置，核对后再操作。');
            } finally {
                clearTimeout(timeout);
                saving = false;
                next.disabled = back.disabled = skip.disabled = false;
                dialog.removeAttribute('aria-busy');
                if (step === -1) { key.value = ''; back.hidden = true; }
                next.textContent = step === -1 ? '重新读取' : '保存并进入工作台';
            }
            if (success) {
                const refreshBooks = changed();
                const refreshAi = Boolean(selected());
                close();
                if (refreshBooks) loadCategories({reloadCurrentQuestion: !window.isEditorModified?.()});
                if (refreshAi) fetchConfigStatus();
                window.showToast?.('设置已保存。以后可从工作台重新打开设置向导。', 'success');
            }
        }

        open.onclick = () => start(false);
        skip.onclick = close;
        provider.onchange = updateProvider;
        back.onclick = () => display(step - 1);
        next.onclick = () => {
            if (saving) return;
            if (step === -1) return start(false);
            if (step === 2) return save();
            if (step === 1 && selected() && !selected().configured && !key.value.trim()) {
                message('请粘贴平台提供的密钥，或选择暂不使用 AI。');
                key.focus();
                return;
            }
            display(step + 1);
        };
        if (location.hash === '#setup') {
            history.replaceState(null, '', location.pathname + location.search);
            start(false);
            return;
        }
        try { if (localStorage.getItem(dismissed)) return; } catch (_) { /* Still allow manual setup. */ }
        start(true);
    }

    document.addEventListener('DOMContentLoaded', () => {
        // Reloading returns home. The feature scripts restore their own data.
        window.selectWorkspace('dashboard', '工作台');
        bindTeacherSetup();
    }, { once: true });
})();
