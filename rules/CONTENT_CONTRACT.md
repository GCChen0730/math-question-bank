# 题目内容契约

> 本文是 [AGENTS.md](../AGENTS.md) 索引的专题规范，规则与红线同等约束力；改动影响本文记录的技术设计或接口契约时必须同步更新。
> 只记录"从代码里读不出来、且必须遵守"的规则；实现细节以模块 docstring 与 `tests/` 为准，不要追加变更日志或逐条测试清单。

## 1. 通用原则

- **原文保真**：数据库原文不改写。预览兼容、导出适配、清洗都只在**副本**中进行；代码、URL、链接目标、图片路径、TikZ、公式锁、TeX 字面片段与注释一律保护。
- 预览与导出共用同一套 Python 规则（`image_layout`、`fillin`、`math_markdown`、`markdown_tables`、`geometry_symbols`、`content_locks`），前端 `ImageLayoutTools` 等必须与 Python 端一致。
- 修复只作用于今后主动触发的新内容，**不批量迁移历史题**。

- 待核对筛选 `quality` 只在查询时判断：`missing_answer`/`missing_source` 按去除首尾空白后字段为空，`suggested_points` 有任一建议知识点，`missing_main` 缺少已确认主知识点。草稿端语义相同。缺项不等于错题，不自动采纳、改写或降级。来源筛选中 `%`、`_` 按字面量检索。

## 2. 题型与结构

- 选择题选项统一为 `\begin{choices}` + `\item`，剥离原 A./B./C./D. 标号；填空统一 `\fillin`；`normalize_fillin_macro` 只处理明确的裸下划线、连续转义下划线与赋值语境短空线，保留显式 `\fillin` 参数、非空数学下划线与代码/URL。
- 题干末尾的全角/半角空括号在预编译与导出副本中物理抹除，防止与 `\paren` 重叠；只处理该位置的明确空括号或旧 `\paren`。
- 解析框粘贴图片优先于全局粘贴分流；纯文本仍由浏览器处理。
- 小问分段必须保护完整多级公式编号、小数与逗号分隔数字列表（`式(6.9.5)`、`2, 4, 6, 8. 两人` 不能被误判）。
- 段落语义两端一致：双回车=新段落、显式 `\\`=硬换行、单回车=空格；小问标号（`(1)`、`①`）保留段落分隔。
- 题型硬规则优先：题干含 `\begin{choices}` 判 `choice`、含 `\fillin` 判 `fill_in_blank`，其余才采用 AI 建议。AI **不得**区分单选与多选；前端必须由用户手动确认 `single_choice` / `multi_choice` 后才能保存，`unknown` 保留当前题型，禁止用缺失或未知值默认覆盖为解答题。

## 3. 公式与符号

- 新生成的主体分式用 `\dfrac`，上下标与内层小分式用 `\frac`；锁定公式逐字保留。`fraction_style` 只处理明确数学环境中的标准分式。
- 网页注册并支持的兼容符号：exam-zh 正体常数 `\iu/\upi/\eu/\upe`、平行四边形 `\parallelogram` 与 `▱`、真实伸缩圆弧 `\wideparen/\overparen/\widearc`、默认 `\overarc`、`\ang`（含分号度分秒）、`\celsius/℃`、`\perthousand/‰`、`\sfrac`、美元符号预览。PDF/LaTeX 与 Word 只在**导出副本**中适配（`geometry_symbols`），Word 保留可编辑 OMML。
- **不猜测**未收录命令的兼容定义（`\du`、`\uppi`、`\mathbbm`、`\mathds`、`\abs`、`\norm`、`\Var`、`\Cov` 等保持原样并提示核对）。
- 预览副本必须保护完整 `$...$`、`$$...$$`、`\(...\)`、`\[...\]` 边界；数学环境内的 `<`/`>` 转为 `\lt`/`\gt` 再渲染。
- 带编号显示公式的导出：完整唯一顶层 `\tag` 的 `$$...$$` 改用 `\[...\]`；禁止删除编号或回写原文。
- 公式锁：`lock_visible_math` / `reconcile_visible_math` 按原文题段、文字上下文、公式槽位与局部顺序恢复原公式；缺 ID 本身不使整卷失败，但公式变化、重复/未知 ID、位置歧义必须以每题 `source_review` 保留原因，未匹配片段进入 `unmatched_source`，**不得静默遗漏**。恢复先在副本完成分析再原子提交。
- 预览副本把高置信度正文金额与孤立美元渲染为可见美元符号（`\textdollar`），不得把跨句或选项配成数学定界符；`$5$`、`$2+3$`、代码、TikZ、图片路径与公式锁保留，不回写题目。
- 已知公式 ID 的纯数学外壳（`$[[ID]]$`、`$$[[ID]]$$`、`\([[ID]]\)`、`\[[[ID]]\]`）只在实际恢复时整体替换为原片段，避免双重数学模式；未知/重复 ID、复合外壳与字面代码不借此放宽。

## 4. 图片与排版

- 区分**正文锚定图片**与**题末连续图片组**：图片后仍有正文、表格闭合结构、标题或说明时保留原锚点；`tabular/tabular*/tabularx/longtable/tblr/longtblr/talltblr` 单元格内图片不得抽取到题末。Python 用 `image_layout.split_image_anchors`，前端用 `ImageLayoutTools.split`。
- `figure_align`（right/center/bottom_left/bottom_right）、`figure_size`（auto/small/medium/large）、`figure_align_custom` 与 `image_layouts`（按规范化路径存正文图 align/size）是持久字段；布局端点成功后必须把 `figure_align_custom` 置 true；旧 `figure_align` 端点只作兼容且不改尺寸。
- 题干右侧是固定安全窄栏：选 medium/large 必须自动切到下方居右，选 right 时中/大尺寸收敛为 small。
- 尺寸档位两端必须一致（正文 5×4.2 / 8×6 / 10.5×7.5 cm，题末组 5×4 / 8×6 / 11×8 cm；表格图高 ≤4cm；四纯图紧凑选项 ≤3×3cm），网页按 96/2.54 换算，PDF/Word 从同一 Python 档位派生。
- 解答题留白与插图联动：插图在下方时计入留白顶侧；切到 `exam_19` 恢复紧凑布局。
- 正文内 TikZ 导出必须保留矢量源码（有源码的绘图不得降级为预览 PNG），表内绘图受单元格行宽与 4cm 高度限制，正文绘图受行宽与 9×6cm 限制。
- 拆题后处理必须保留 `content` / `answer_markdown` 中的图片引用（尤其 `choices` 各选项、表格单元格、公式待核对位置）；`image_paths` 只登记资源，**不得据此删除正文图片**。
- 图片选项预览按可见内容而非路径长度选择列数，四个纯图片选项优先四列、窄栏降为两列或一列，图片加载后重算。
- 三列比较表导出转为 `\noindent tabularx`（首列 `m{4em}`、正文列 `X`），表内图片受单元格 `\linewidth` 限制；**不得用整表 `resizebox` 把长文本压成过小字号**。

## 5. 教材分类与知识点

- 六套大纲预设（人教 A/B、苏教、沪教、北师大、湘教）由 `curriculums.py` 加载；活跃-镜像模式把各版本位置独立保存在 `question_curriculums`，主表字段反映活跃版本。
- 切换时**优先恢复已存目标镜像**（含空定位、NULL、自定义与目录外历史值），缺源镜像时精确保留当前主表位置；不得因目录名称变化重算，不得借切换重标题目或改题文。
- 首次定位只按真实目标路径、共享稳定编码与完整精确路径判断，**不按展示名相似、关键词或异版章节编号猜测**；无法可靠定位则留空。
- `question_curriculums.knowledge` 是每版本单值小节，空值表示整章定位/待细分；保存或导入不得把章节名复制到小节。旧 `question_sub_knowledge` 关系表保留作历史证据，普通编辑端省略参数以免清空。
- 融合题按当前版本目录顺序选最靠后的实际使用模块（`CLASSIFICATION_PRIORITY_RULE`）；只有选定章节内唯一且有依据的小节才返回小节。
- 独立考查知识点三表（`knowledge_points` / `knowledge_point_curriculums` / `question_knowledge_points`）与旧小节、自由 `tags` 分开；`name` 用于展示、`original_name` 保留来源原名，改名不改编码、来源、关联或标注。
- 知识点目录是数据（`mathbank/resources/knowledge_points.json`），由 `knowledge_points.py` 校验并幂等播种，**不在启动时猜测题目标注或覆盖用户目录**；来源身份必须保留（`zxxk:catalog:<正整数>` 不能冒充智学网编码）。
- AI 知识点分类与教材定位相互独立；`placement_valid` 单独表示定位可用性，册章失败仍须返回已校验知识点。点码、角色、逐字依据必须校验，**禁止自造点码、篡改题文或宣称教师复核**。
- 筛选语义：知识点条件与教材条件以 AND 组合；默认匹配全部已有标注（`knowledge_point_status=all`），历史 `suggested` 与 `confirmed` 一视同仁，不做启动期批量改写。
- 启动自愈只规范有明确对应关系的册名别称（`heal_database_curriculum_names`），必须保留主表与各版本镜像中的全部已有知识点（含章节级、历史、自定义与其他版本）；标签不在当前预设名单中不等于无效，**启动不得据此清空或强制改写**。
- 非法显式 `curriculum_version` 必须拒绝，不能静默退回人教 A；只载入预设不写库，保存配置后才切换。

## 6. 序号与引用

- 全局显示序号由 `question_ordering` 用 `COALESCE(display_order,id),id` 动态计算；稳定 `id`、试卷与交叉引用身份不因整理顺序改变。有洞或重复的排序值不得当连续题号。
- 原书交叉引用（`question_source_labels` / `question_references`）按书名 + 例/变式类型 + 完整原号定位，**不复用**会传递合并整组的 `association_group_id`；同书多目标保留歧义，目标删除后置空并显示"目标已删除"，不得因主键复用指向新题。
- 引用与目标序号必须用同一个真实 SQLite 读快照读取；网页只在原文字、跨度与上下文吻合时添加受控内部跳转（DOM API，不放宽全局净化）。
- 同题可保留多个归并原号；不同书的同号不得混用；正文用《书名》明确限定时按该书名定位，不能自动套用来源题的书名。
- 连续原号范围逐成员保存目标外键；跨层、逆序、过长或不确定范围保留未解析原因，不猜测题意。
- 导出副本只显示导出时的题库序号，与试卷重排题号明确区分；原文、图片与数据库题文字节不因此改写。
