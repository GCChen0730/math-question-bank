# 架构与模块地图

> 本文是 [AGENTS.md](../AGENTS.md) 索引的专题规范，规则与红线同等约束力；改动影响本文记录的技术设计或接口契约时必须同步更新。
> 只记录"从代码里读不出来、且必须遵守"的规则；实现细节以模块 docstring 与 `tests/` 为准，不要追加变更日志或逐条测试清单。

## 1. 定位

本地运行的半自动化数学题库管理工作台——图文混排数学题目的收集、标签化、OCR 识别、AI 辅助解析、组卷与导出。追求极简部署，**不做多用户与云端同步**。

## 2. 技术栈（不要引入替代品）

- 后端 Python 3.10+ / FastAPI；数据库 SQLite + SQLAlchemy。
- 前端纯 HTML + 原生 JS，**无构建、无打包**；Tailwind CSS、FontAwesome、Inter/Outfit 字体、KaTeX 全部本地化于 `static/lib`，支持完全离线与系统字体降级。
- 公式渲染用 KaTeX，题干/解析/导入/组卷预览共用同一套预处理。

## 3. 后端模块地图

完整清单见 `mathbank/`（共 160+ 模块）。按领域定位：

| 领域 | 主要模块 |
|---|---|
| 入口与生命周期 | `main.py`（`uvicorn main:app` 兼容入口）、`health.py`、`task_manager.py`、`server_config.py` |
| 路径与存储 | `paths.py`（唯一锚点）、`storage_access.py`、`asset_security.py`、`asset_lifecycle.py`、`tiered_storage.py` |
| 数据层 | `database.py`、`db_migrations.py`、`backup.py`、`question_queries.py`、`question_search.py`、`question_reads.py`、`question_ordering.py` |
| 题目内容 | `question_assets.py`、`question_duplicates.py`、`question_references.py`、`image_layout.py`、`fillin.py`、`fillin_placeholders.py`、`fraction_style.py`、`math_markdown.py`、`markdown_tables.py`、`geometry_symbols.py`、`content_locks.py`、`source_comments.py` |
| 教材与知识点 | `curriculums.py`、`knowledge_points.py`、`sub_knowledge.py`、`ai_knowledge_points.py`、`knowledge_*`、`import_classification.py` |
| AI 调用 | `ai_providers.py`、`ai_http.py`、`ai_json.py`、`ai_stream.py`、`ai_responses.py`、`ai_timeouts.py`、`ai_classification.py`、`prompts.py` |
| 文档导入 | `pdf_*`（45 个）、`docx_*`、`word_*`、`mtef_helper.py`、`omml_helper.py`、`mathml_helper.py`、`document_task_store.py`、`document_projects*.py`、`source_*` |
| 组卷与导出 | `paper_api.py`、`paper_helper.py`、`paper_layout.py`、`paper_parse.py`、`paper_selection*.py`、`paper_standards.py`、`word_export_helper.py`、`word_math.py`、`word_lists.py`、`export_preflight.py`、`latex_diagnostics.py`、`runtime_components.py` |
| 分享与同步 | `library_transfer*.py`、`sync_helper.py`、`background_export.py`、`content_sources.py` |
| 只读检索 | `agent_reads.py`、`agent_api.py` |
| 域路由（FastAPI） | `questions_api.py`、`knowledge_api.py`、`upload_api.py`、`ai_tools_api.py`、`tasks_api.py`、`library_transfer_api.py`、`paper_export_api.py`、`system_api.py`、`static_pages_api.py`、`settings_api.py`、`paper_api.py`、`question_delete_api.py`、`agent_api.py`、`document_project_api.py`、`mineru_api.py` |
| 领域实现（由 main.py 迁入） | `document_pipeline.py`（文档编排与后处理）、`question_write.py`、`question_duplicate_service.py`、`metadata_config.py`、`system_service.py`、`tikz_compile.py`、`ocr_service.py`、`latex_diagnostics.py`、`startup.py`（生命周期/中间件/启动序列）、`call_ledger.py`（付费调用台账）、`fillin.py` |

## 4. 前端脚本职责

`static/index.html` 按序加载，无捆绑：

| 脚本 | 职责 |
|---|---|
| `api.js` | 安全边界、全局状态、设置、超时与共享工具 |
| `editor.js` + `editor-02-drafts.js` + `editor-03-sidebar.js` + `editor-sidebar-autocomplete.js` | 题库、草稿、编辑器侧栏与来源自动完成 |
| `ocr.js` | 单题识图与截图 |
| `import.js` + `import-02-diagnostics.js` … `import-07-tikz.js` + `document-import-session.js` + `document-import-queue.js` | 导入拆卷、诊断、任务、解析列表、保存与 TikZ |
| `paper-utils.js` + `paper.js` + `paper-02-filter.js` … `paper-05-export.js` | 组卷、筛选、流式加载、A4 与导出 |
| `dashboard.js` | 首页与统计 |
| `qa.js` + `qa-data.js` | QA 工作区（数据先于逻辑加载） |
| `storage-status.js` | 存储状态 |
| `workspace.js` | 导航与工作区（最后加载） |

加载顺序以 `static/index.html` 的 `<script>` 标签为准；数字前缀只表示同一域内的先后（`editor-sidebar-autocomplete.js` 插在 `editor.js` 之后）。新增能力挂到对应域脚本，不要新建平行入口。状态单一来源约定见 AGENTS.md §1.4。

### 4.1 HTML partial 展开

- `static/index.html` 只保留页面骨架、脚本标签与 `<!-- INCLUDE:<name> -->` 占位；整块弹窗（如设置、统计）放在 `templates/partials/<name>.html`。
- `mathbank/static_pages_api.read_index` 在响应时展开占位；`tests/frontend_sources.read_index_source()` 用同一规则展开供源码断言。两处清单必须同步，新增片段要同时登记。
- partial 只放被动标记，不放 `<script>`；脚本顺序仍由 `index.html` 决定。发布包按目录复制 `templates/`，新增片段无需改打包白名单。

## 5. 组件化与兼容层

- `main.py` 现约 1.2k 行，只剩**装配 + 兼容层**：FastAPI 实例与中间件挂载、`app.include_router`、启动序列调用，以及 80+ 个签名不变的转发包装/别名。新增路由写进对应域 `*_api.py`。
- **兼容层约定**（保护 `monkeypatch main.X` 的测试语义）：域模块对 main 命名空间的引用必须**晚绑定**——路由体用模块级 `_host.X`（`bind_host(main)` 注入），迁移实现用 `host` 首参或由 main 包装器同步补丁面；`main.<名>` 保留原签名的包装/别名。
- 迁移既有函数时的三件套：域模块实现（`host`/`_host` 晚绑定）→ main 包装器或别名 → 更新源码抽取类测试的读取路径与 `_host` 视图。

## 6. 运行环境补充

- `pdf-inspector` 固定 `1.26.1`，只调用原生提取 API，不启用上游 OCR 或下载其模型。
- Windows 上传静态路由拿到的是 Starlette 原生路径，匹配 URL 前缀前只转换分隔符，**不得**放宽路径穿越与私有恢复区访问校验。
- 文档工程的 `.lease` 必须是真正的跨进程共享读/独占删除锁（Windows 用 `LockFileEx`，不能把 CRT `LK_NBRLCK` 当共享锁）。
