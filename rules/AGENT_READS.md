# Agent 只读取题层

> 本文是 [AGENTS.md](../AGENTS.md) 索引的专题规范，规则与红线同等约束力；改动影响本文记录的接口契约时必须同步更新。
> 字段契约见 `docs/AI_DATABASE_GUIDE.md`。

- `mathbank.agent_reads.AgentReader` 是 `scripts.search_questions` 与 `GET /api/agent/*` 的共同读取层，以 SQLite `mode=ro` + `PRAGMA query_only=ON` + 显式读事务访问现有库；**不得**调用应用初始化、迁移、目录播种或写回分类。
- 搜索默认 20 题、每页最多 100；批量 ID 有界并返回 `missing_ids`，不得静默丢弃非法 ID。
- 知识点先以名称/原名/别名发现稳定编码，再按主辅、any/all、来源与教材路径组合；用户自定义难度与题型从只读元数据发现，不写死旧枚举。
- `candidate` 用于候选筛选、`teaching` 保留完整题文与评析、`evidence` 才展开审核依据；`confirmed` 不代表题文或答案已核验。
- 资产清单区分题干/解析/评析/参考图，报告缺图与尺寸，不返回图像 base64；CLI 可给经校验的本地绝对路径，HTTP 不暴露本机绝对路径。
- 同一快照内批量补载知识点、教材映射、引用与来源标签；稳定 ID 与动态显示序号分开。
- CLI `--include/--exclude [FIELD=]TEXT` 可重复传入，先筛选再计数分页；`--seq-nums` 批量取详情，`--no-seq-num` / `include_seq_num=false` 省略题号。
