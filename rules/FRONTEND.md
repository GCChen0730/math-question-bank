# 前端与交互

> 本文是 [AGENTS.md](../AGENTS.md) 索引的专题规范，规则与红线同等约束力；改动影响本文记录的技术设计或接口契约时必须同步更新。
> 只记录"从代码里读不出来、且必须遵守"的规则；实现细节以模块 docstring 与 `tests/` 为准，不要追加变更日志或逐条测试清单。
> 加载顺序、语法下限与状态单一来源等**基本编程规范**见 AGENTS.md §1.4。

## 1. 渲染管线

- 预览统一走 `parseMarkdownWithMath` → `sanitizeRichHtml` / `renderQuestionPreviewContent`；题文插值必须转义；图片 URL 经 `safeImageUrl` 限制同源光栅。
- 转义函数有多套（`escapeText`/`escapeAttribute`/`escapeHtml`/`escapeEditorMetaText`），新增插值点要显式选对函数，不要假设已转义。
- 选择题预览必须完整展示题干、全部选项与图片，禁止套用题干摘要的行数截断；`adaptChoicesGridLayout` 在 KaTeX 完成后调用，按实测宽度降级 4/2/1 列。
- 独立公式编号（`\tag`/`\tag*`/`leqno`）按完整固有宽度排版，超宽整行横向滚动，不缩小字号、不改第三方 KaTeX。

## 2. 异步与竞态

- 列表与流式加载用 `AbortController` + 递增请求序号保证最后一次请求胜出；切题用 `EditorState.generation` 会话保护，迟到响应一律丢弃。
- 保存、导出、导入用单次执行门；等待期间内容变化时停止旧请求。
- 离开未保存（Dirty）页面走"存入本地库/暂存草稿/离开/返回"决策流；草稿存 LocalStorage `mathbank_local_drafts`。
- 刷新只重置工作区路由，不清空本地草稿、已选题目或试卷信息。
- 编辑器与关联本地草稿保留原始 `revision`、题目创建时间。提交和组卷改图请求携带 `expected_revision` 及可得的 `expected_created_at`；旧草稿绝不自动绑定最新修订。只允许同一题目、同一基线的成功回执推进修订。历史载入仅恢复题文、解析、评析及配图布局，保留现有分类、来源与关联，明确标记未保存。

## 3. 可访问性与移动端

- 375px 宽度下编辑器、侧栏与弹窗必须可操作；主要触控目标 ≥44px。
- 统一弹窗支持焦点陷阱、`Esc` 关闭、背景不可聚焦与关闭后焦点恢复；打开时默认聚焦标题或语境容器，**不自动选中关闭按钮或第一个操作控件**（除非显式 `autofocus`/`initialFocus`）。
- 加载按钮同步 `disabled`/`aria-busy`；尊重 `prefers-reduced-motion`。
- 高度先用 `vh` 后备再用 `dvh` 增强，兼容旧内核。
- 全局 tooltip 由 `api.js` 事件代理接管 `title`/`data-tooltip`（移入 500ms 显示），不要再加原生 `title` 造成双气泡。

## 4. 特定功能契约

- **兼容本地 PDF 工程**：`retention` 为 `temporary` 时才按 `expires_at` 到期；初始机器稿不触发保护，工作稿保存后自动保护（`edited`），无法区分来源的旧工作稿从严保留。列表可长期保留（`pinned`）或确认恢复七天清理；`PUT /api/document-projects/{id}/retention` 提交 `keep`、`expected_revision`、`expected_retention_version`，不更改工作稿修订号，冲突应刷新后再确认。恢复清理后再次保存工作稿会重新保护；手动删除仍需确认。保留不等于备份，不改变云端模式禁用本地工程的边界。

- **QA 工作区**：`static/js/qa-data.js` 是唯一内容源，条目 `id` 保持稳定，`sources` 只存北京时间日期与消息序号，不记录账号或联系方式；正文仅用 `textContent` 写入并用原生 `details/summary` 展开；不调用模型、不写题库或草稿。`MATHBANK_QA_ENABLED=0` 只是本机关闭，不得写成全用户默认。
- **手动删题**：先 `GET /api/questions/{id}/delete-impact` 预览试卷题号、分值、总分变化与被引用数；确认时带回 `X-Question-Delete-Revision`，由后端在写事务内复核，收到 409 重新读取并再次确认；图片清理在提交后运行。
- **关键词条件**：最多 8 条、每条最多 64 字符、字面匹配，包含与排除取交集；正式题库用 `GET /api/questions` 的重复 `search_rule`，组卷 AI 选题用 `search_rules`；筛选不删改已选题。
- **组卷题卡来源**：只作选题辅助信息，不进入 A4 正文、打印或 PDF/Word 导出，不参与分页测量。
- **首页月份统计**：「本月新增」按北京时间（UTC+8）确定月份，与 `/api/stats` 的 `daily_adds` 一致，不随浏览器时区变化。
- **编辑器层级**：编辑器 `z-index: 49`（高于主导航 45、低于共享确认框 50）；未保存与分类缺失提示必须显示在编辑器上方。
- **导入后的编辑保护**：导入或后台刷新只能更新题型/难度选项，不得改写当前编辑值或重置 Dirty 基线。
- **绘图入口**：「新增绘图」必须打开空白工作台并追加新图；已有或 OCR 生成的绘图只能通过卡片入口带资产 ID 修改，禁止新增入口隐式覆盖旧图。
- **搜索副本**：仅在搜索副本中遮蔽题干/解析/评析里完整图片引用的目标地址（保留替代文字、正文与公式），不改数据库；`#正整数` 按全库动态题号定位。
