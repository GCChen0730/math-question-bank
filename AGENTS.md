# AGENTS.md — 本地化数学题库管理系统 开发与 AI 代理指南

本文件是面向 AI 代理与开发者的**唯一入口规范**：红线 + 基本编程规范 + 专题索引。领域专题规则拆分在 `rules/` 下（见 §2 索引），与本文件同等约束力。

**维护规则**
- 变更影响技术设计、接口契约、验证方式或发布流程时，必须同步更新本文件或对应专题文档；禁止维护内容重复的平行指南。
- 只记录"从代码里读不出来、且必须遵守"的规则；实现细节以模块 docstring 与 `tests/` 为准。
- **不要**追加功能说明、变更日志、历史决策叙述或逐条测试文件清单（本文件曾因此膨胀到 337KB）。
- 新增专题文档时：放入 `rules/`、在 §2 登记（`rules/` 随仓库跟踪，且发布仅复制显式白名单，开发规范不进便携包）。`docs/` 是本机数据与计划目录（试卷材料、内部计划、浏览器 QA 证据等），默认被 Git 忽略，仅跟踪 `docs/AI_DATABASE_GUIDE.md` 与 `docs/images/`；不得把开发规范写进 `docs/`。

## 0. 红线（任何任务都不得违反）

### 0.1 权限与流程
- 版本号只在用户明确要求时修改 `mathbank/__init__.py` 的 `__version__`。
- 只有用户明确要求本地打包时才运行 `scripts/build_release.py`，产物只留本地。
- **禁止**创建、移动、删除或推送 Git Tag；**禁止**创建、编辑、发布或上传 GitHub Release。用户说"同步到 GitHub"时，只推送当前代码分支。
- 每次推送后须核对中文 `README.md`、英文 `README_EN.md` 与题库介绍网页，按实际变化同步（安装启动、配置、使用步骤、版本边界、链接）；仅内部实现变动时说明核对结论即可。介绍站仓库的提交、推送与公网发布须用户明确授权，未授权时只做可审阅的本地更新；制作教程不读真实题库、密钥，不调用付费 AI。
- 云题库只在用户明确要求时适配，不自动同步、不在后续任务补漏。
- 完成本地程序更新或版本号调整后，自行按正常关闭/启动流程重启服务，等待 `/healthz` 就绪并回读 `/api/version`，确认 `current_version` 与本地 `__version__` 一致后再报告完成；保留未保存编辑，不强制终止进程。
- **会话/需求快照提交**：每次开启新会话或收到新的功能开发要求时，核对本地提交状态并生成一个新的本地 commit；不 push、不合并。
- 其他情况未经用户要求不提交代码；任何情况下不改写 git 历史。

### 0.2 仓库与隐私边界
- 必须被 Git 忽略：`.env` 与 `.env.*`（含 `.env.bak` 等副本）、`.system_generated/`、本地 `.db/.sqlite/.sqlite3` 及其日志与备份后缀、真实上传、完整备份、生成审计、构建与 Release 产物。仅根目录脱敏 `.env.example` 可跟踪。
- 不用宽泛的 JSON/图片忽略规则屏蔽正常运行资源与产品 fixtures；本机工具按**精确路径**排除。
- 发布前用 `git check-ignore --no-index` 核对敏感与允许路径，并确认 `git ls-files -ci --exclude-standard` 无意外已跟踪的隐私文件。
- `/static_副本/` 是本机上传副本，整目录忽略；不得作为应用静态资源，不得提交。
- 冻结材料、模型回执、隔离试导入与执行记录只留被忽略的本机 artifact；不公开真实本机路径、凭据位置或历史进程记录。
- **本机内部工具**（不进入公开 Git 与便携包）：`scripts/zhixue_archive_preview.py`、`scripts/zhixue_formula_check.js`、`mathbank/zhixue_archive_conversion.py` 及各自专用测试；`classification_proposals`、`knowledge_backfill`、`knowledge_backfill_apply`、`association_batch`、`question_exchange`、`difficulty_batch`、`scripts/difficulty_classify.py`、`scripts/resources/`、`scripts/migrate_word_math_private_chars.py`、`scripts/backfill_question_references.py`、`scripts/audit_subquestion_numbering.py` 及各自专用测试。它们只生成冻结快照、提案、清单与异常报告，**不提供正式写库入口**，不改运行服务与版本号。
- `scripts/build_release.py` 留在源码 Git，但构建脚本本身不进便携包。
- 本机批处理写入正式库前必须有：父任务审阅清单（绑定精确提案哈希）、运行锁、已复验完整备份、单事务、逐表校验未涉及字段不变、精确回滚值。工程不自动批准或应用分类/难度/关联猜测。

### 0.3 数据安全
- 测试与验证只用隔离副本：临时源码副本、临时库、无真实上传/保留区/凭据。**不得**向正式题库写测试数据，**不得**为测试卸载用户数据盘、删除真实图片或调用付费 AI。
- 破坏性操作（迁移、恢复、批量回填、批量改写）一律备份优先，不得跳过完整性校验，不得在服务运行时替换数据库。
- 不删除采集原档、不猜修缺失内容、不把技术故障判作原题低质。

### 0.4 代码安全
- 不可信内容（题干、答案、评析、来源、标签、AI/OCR/导入结果、图片属性）写入 `innerHTML` 前必须经 `MathBankSafe` / DOMPurify 白名单净化。
- 可展示图片只允许同源 `static/uploads/` 下的被动光栅格式；`X-Local-Token` 只附加到同源 `/api/` 请求。
- 不引入前端构建工具或 Node 运行时依赖；不修改第三方库（KaTeX、Tailwind、DOMPurify 等）源码，不放宽 KaTeX `trust`。
- 不在日志、错误响应或诊断中输出密钥、Token、原始题文、模型原始回复或本机绝对路径。
- 控制令牌泄露后必须在服务停止时更换本地文件再启动；添加忽略规则不能撤回历史提交中的凭据。

## 1. 基本编程规范

### 1.1 路径、配置与常量来源
- **路径单一来源**：所有持久化文件与捆绑资源路径必须从 `mathbank.paths` 获取，以 `PROJECT_ROOT` 为锚点。禁止 `os.getcwd()`、`./data_backup` 或"脚本所在目录即数据目录"这类隐式假设；从任意工作目录启动服务或 CLI 都必须访问同一份数据。
- `main.py` 在导入业务模块前加载项目路径下的 `.env`；容量、超时等配置在主入口解析后冻结，改动须重启。
- 容量与超时的唯一来源：`mathbank.processing_limits`（图片/文档/页数/并发上限）、`mathbank.ai_timeouts`（普通 AI 默认 900s、文档 AI 默认 1800s，`.env` 可在 60–7200 内覆盖）、`mathbank.processing_timeouts`（本地编译/转换）、前端 `MathBankTimeouts`。不要在业务模块里另写常量。

### 1.2 模块边界
- 根目录 `main.py` 是 `uvicorn main:app` 兼容入口；**领域能力统一在 `mathbank/`**，运维、迁移、检索与 Release 工具统一在 `scripts/`（从项目根目录用 `python3 -m scripts.<模块>` 运行）。
- 禁止在根目录新增业务模块，禁止复制供应商判断规则。
- `main.py` 已完成组件化（约 1.2k 行：装配 + 兼容层）；路由在 `mathbank/*_api.py`，编排与领域实现在 `mathbank/`。新增领域逻辑一律进 `mathbank/`，兼容层约定见 `rules/ARCHITECTURE.md` §5。
- 前端新增能力挂到既有脚本，不要新建平行入口（脚本职责见 `rules/ARCHITECTURE.md`）。

### 1.3 跨平台与编码
- **Windows 日志编码**：`main.py` 必须在导入可能输出日志的业务模块前把 stdout/stderr 设为 UTF-8；被导入模块不得在模块顶层打印 Emoji 或依赖终端编码的字符。
- **跨平台文件写入**：`os.fchmod` 等仅 Unix 可用的接口必须经 `getattr`/能力探测调用，任何失败路径都要关闭 fd 并清理临时文件；不能只捕获 `OSError` 假设接口存在。
- PyMuPDF 统一 `import pymupdf as fitz`（禁止已弃用的 `import fitz`）。
- Python/JS 源码固定 LF、BAT 固定 CRLF；源码字节契约不得通过改变预期哈希绕过。
- 较大的 Node 行为脚本通过 UTF-8 stdin（`node -`）执行，避免单参数长度限制。

### 1.4 前端语法与状态
- 脚本按 `static/index.html` 顺序级联加载，**任何语法错误都会挂起 `DOMContentLoaded` 使界面死锁**。修改后逐文件 `node --check static/js/*.js`。
- **禁止正则后行断言** `(?<!...)` / `(?<=...)`（Safari <16.4 与移动端 WebView 会致命报错），改用捕获组或字符串拆分。
- 代码使用可选链 `?.` / `??`（隐含 ES2020 下限），不要再引入私有字段、`replaceAll`、`.at()` 等更晚的语法。
- 缓存击穿由后端 `read_index` 按前端资源修改时间自动追加 `?v=时间戳`，开发者不手改 HTML 版本号。
- `static/index.html` 只保留骨架与脚本标签；整块弹窗/工作区放 `templates/partials/<name>.html`，用 `<!-- INCLUDE:<name> -->` 占位，由 `mathbank/static_pages_api.read_index` 展开。新增片段必须同步 `tests/frontend_sources.read_index_source()` 的清单；partial 内不写 `<script>`，脚本顺序仍由 index 决定。
- Tailwind 自定义色含逗号时必须写 `rgba(var(--brand-xxx-rgb), <alpha-value>)`，**禁止** `rgb(var(--x-rgb) / <alpha-value>)`。
- **状态单一来源**：`EditorState`（当前题/草稿/模式）、`TikzState`（`contentAssets`/`answerAssets`）、`FigureLayoutState`（含 `imageLayouts`）、`KnowledgePointState` 均定义在 `api.js`，草稿、Dirty 比较、保存快照与过期请求保护都读写它们。禁止引入平行全局变量（尤其 `lastOcrOriginalImagePath`、`contentLastCompiledTikzPath` 这类历史遗留）。

### 1.5 测试与验证
- 只跑与改动相关的测试；测试必须使用隔离副本（临时源码副本、临时库、无真实上传/保留区/凭据），不写正式题库、不调用付费 AI、不用长时间 sleep 证明时限。
- 并发/事务用例必须用独立文件 SQLite 连接与真实外键/WAL 设置，**不得**用共享单连接 `StaticPool` 的会话关闭回滚代替生产并发行为，也不得靠重试或放宽外键掩盖失败。
- 接口与浏览器测试从项目根目录运行。
- **全量或长时间测试必须用受控运行器**：`python3 -B -m scripts.run_checks --timeout 1200 -- -q`。禁止前台 `pytest | Tee`（会缓冲日志且超时只杀 shell）；运行器负责日志心跳、最后用例、超时/停滞检测和整棵进程树清理。超时或停滞返回 124，先清理残留进程再重试。

```bash
# 普通单元/接口测试
python3 -B -m pytest tests/test_<area>.py

# 全量/慢测试（推荐）
python3 -B -m scripts.run_checks --timeout 1200 -- -q

# 真实浏览器（需要 agent-browser CLI 与 Chromium）
MATHBANK_TEST_BROWSER=1 python3 -B -m pytest --noconftest tests/test_<area>_browser.py

# 原生编译 / 原生公式（需要 XeLaTeX 或 Pandoc）
MATHBANK_TEST_<X>_NATIVE=1 python3 -B -m pytest --noconftest tests/test_<area>.py

# 依赖一致性 / 前端语法
python3 -m pip check
node --check static/js/*.js
```

- 改动涉及启动器时：`bash -n 启动题库系统.command`（macOS）、BAT 的 ASCII/无 BOM/CRLF 守卫。
- 改动涉及隐私边界时：`git check-ignore --no-index` + `git ls-files -ci --exclude-standard`。
- 浏览器与原生专项必须**实际核对渲染结果**（公式内容、题图同页、缺字、圆弧形状、OMML 字形），不能只以请求成功或节点数量判定通过。
- Pillow 读取畸形 EXIF 的 `SyntaxError` 统一转为 `InvalidImageError`，上传与 OCR 在请求模型前返回 400。
- 停止服务式恢复测试在替换数据库前关闭会话并释放连接池。

## 2. 专题规范索引

| 文档 | 内容 | 何时阅读 |
|---|---|---|
| `rules/ARCHITECTURE.md` | 定位、技术栈、后端模块地图、前端脚本职责、运行环境补充 | 首次接手、定位模块 |
| `rules/DATA_LAYER.md` | SQLite、迁移、事务边界、备份与恢复、资产与图片生命周期、外置存储、查重与关联 | 改数据库、迁移、备份、图片、查重 |
| `rules/CONTENT_CONTRACT.md` | 原文保真、题型与结构、公式与符号、图片与排版、教材分类与知识点、序号与引用 | 改题文处理、预览、知识点、引用 |
| `rules/AI_IMPORT.md` | 供应商与思考参数、超时重试并发预算、结构化输出、来源保真、PDF / Word / TeX / Markdown 导入 | 改模型调用、导入、OCR、核验 |
| `rules/PAPER_EXPORT.md` | A4 预览与分页、LaTeX/PDF、Word 导出、题库分享包 | 改组卷、导出、分享 |
| `rules/FRONTEND.md` | 预览渲染管线、异步与竞态、可访问性与移动端、特定功能契约 | 改 `static/js`、`index.html`、交互 |
| `rules/OPERATIONS.md` | 启动器、Release 构建、依赖、CI、已知限制与风险 | 改启动、打包、依赖、CI |
| `rules/AGENT_READS.md` | Agent / CLI 只读取题层 | 改 `agent_reads`、`search_questions` |
| `docs/AI_DATABASE_GUIDE.md` | Agent 只读字段契约 | 同上 |
