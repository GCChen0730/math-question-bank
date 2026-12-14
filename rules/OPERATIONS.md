# 启动、发布与运维

> 本文是 [AGENTS.md](../AGENTS.md) 索引的专题规范，规则与红线同等约束力；改动影响本文记录的发布流程或运维契约时必须同步更新。
> 只记录"从代码里读不出来、且必须遵守"的规则；实现细节以模块 docstring 与 `tests/` 为准，不要追加变更日志或逐条测试清单。

## 1. 启动器

- 设计优先级：**简单、可靠、让用户正常使用**。只检查 Python 版本、必需运行组件与依赖是否可用，缺失时尽量自动补齐并显示具体原因；只保留端口冲突提示、重复启动协调与网页就绪等待。
- **禁止**因假设性攻击风险引入 PID/进程身份、历史状态、Release 清单或文件哈希等启动门槛；辅助记录缺失、损坏或过时不得阻止可用环境启动（不取消数据库一致性、备份恢复保护与发布构建检查）。
- 不读取旧 PID、不调用 CIM/netstat/lsof、不核验进程创建时间或进程树、**不自动停止任何现有服务**。以目录摘要 + 实时实例 ID 核对归属后复用；旧记录缺失只使归属待确认，不阻止已验证的新服务或空闲环境启动。
- 默认端口 8000，最多检查 20 个候选（8000–8019），**必须终端明确输入 `y`/`yes` 才换端口**；`MATHBANK_PORT` 固定端口不漂移。端口记忆写入被忽略的 `.system_generated/launcher-settings.json`，损坏回默认。
- 生产式双击启动不得带 `--reload`；等待 `/healthz` 最长 60s、单次 2s、直连本地不走代理。
- 网页 `/api/shutdown` 的本地 Token 与实例 ID 校验保留，以正常退出释放数据库。
- Windows `.bat` 必须无 BOM、7-bit ASCII、纯 CRLF；macOS `.command` 只找项目 Python 或本机 Python 3.10+，再调用 `scripts.local_launcher`。
- macOS 包不内置 Python；`venv` 不兼容时先保留临时备份并自动重建，仅在新服务通过健康检查后清理备份。
- 日志统一写 `.system_generated/server.log`；以传给子进程的 `MATHBANK_LAUNCH_ID` 对应 HTTP `server_instance_id` 区分本次服务，不依赖系统 PID。
- `requirements.sha256` 仅作缓存，写入失败不得阻止启动。

## 2. Release 构建

- 应用文件用**显式白名单**，禁止测试、隐藏文件、数据库、日志与上传残留；`docs/`、`tests/` 及测试缓存不得进包（暂存树与最终 ZIP 两层校验）。
- Windows 包内嵌 Python 3.10 与本地 VC++ 运行时；Python 嵌入运行时、官方 NuGet 包与 VC++ 运行库必须用默认 TLS、固定 SHA-256 与原子下载，缓存每次复验。VC++ 固定 Visual Studio 2026 Stable `Microsoft.VC.14.51.CRT.Redist.X64.base` 14.51.36247，只从正式 `VC\Redist` x64 提取未修改的 `msvcp140.dll`、`vcruntime140.dll`、`vcruntime140_1.dll`，禁止 `debug_nonredist`/preview。
- `python310._pth` 必须同时包含应用根目录 `..`、`site-packages` 与 `import site`。
- 构建后执行源码/运行时 smoke，写 `RELEASE-MANIFEST.json`，完成 ZIP CRC、清单内文件 SHA-256 与外部 `.zip.sha256` 校验；**任何异常必须非零退出并删除部分产物**。
- 构建验证不得在暂存目录生成 `__pycache__`/`.pyc`。
- 便携升级：先完整备份 → 网页关闭服务 → 解压新版到临时目录 → 按系统步骤复制程序文件；保留数据库及 WAL/SHM、`.env`、`data_backup/`、`static/uploads/`、`.system_generated/` 与 `venv/`。日常启动**不**执行清单或哈希核验。
- 覆盖升级细节：Windows 先备存旧内嵌 `python/` 再覆盖同名文件；macOS 分两批复制（先根目录除 `static/` 外，再只复制新版 `static/` 中除 `uploads/` 外的内容），**旧 `static/uploads/` 保留原位，禁止替换整个旧 `static/`**。
- `.gitattributes` 固定 BAT CRLF，构建器须复验暂存文件与 ZIP 原始字节。
- 依赖运行时净化只按显式审查清单移除非运行时测试/文档目录；Word 模板所需的 `.rels` 关系元数据必须保留并纳入清单校验。

## 3. 依赖

- `requirements.txt`、`requirements-dev.txt`、`requirements-windows.txt` 全部精确 pin；Windows 交叉构建读 `requirements-windows.txt`，目标平台依赖必须显式固定，**禁止依赖构建主机的 `sys_platform` marker**；下载 wheel 必须用 `sys.executable -m pip`。
- 已知风险：Python 3.10 固定 Pillow 12.3.0（注释自认非安全修复，仍有已知图片解码漏洞），≥3.11 用 13.0.0。不要把它描述成全平台安全升级完成。

## 4. CI

- Linux（Python 3.10/3.14）跑全套应用回归 + JS 语法检查；Windows 3.10 跑分享回归（含中文空格路径）；Windows 3.11 跑全套 + 原生锁；另有 pandoc-native 与 release-guards。
- 浏览器专项与原生排版专项（XeLaTeX/Pandoc）**不在 CI**，依赖本机 opt-in 执行记录；不得把本机通过当作 CI 覆盖。

## 5. 已知限制与风险（改动前先看）

1. **局域网监听无读鉴权**：`MATHBANK_HOST` 设为非回环时，GET 接口无鉴权可读全库，且本地 Token 随首页 HTML/非 HttpOnly cookie 下发。启用前必须告知用户风险；默认只监听回环。
2. **PDF 平行协议过多**：8 套拆题/题稿协议并存，回归成本极高。新功能只走主路由，历史协议只读。
3. **文档用量累计不是账单**：仅持运行锁的正式服务可写 `.system_generated/ai_usage_totals.json`；历史基线加本次数字汇总原子覆盖，历史损坏或不可读时不得覆盖、阻断启动或模型请求；保存失败只显示上次保存值，下次写入补齐本次进程，异常退出可能漏计。每卷预算、任务明细、幂等键仍只保留在当前进程（重启清零），且幂等只防重复记账；不重复发送依赖任务 `client_request_id` 去重与各阶段结果缓存。各阶段 `MAX_CALLS` 仍是子上限，默认核验→修正→复核链会叠乘调用次数。
4. **保留区无自动过期**：`.system_generated/retained_uploads/` 只增不减，不承诺释放磁盘。
5. **模型输出兼容边界**：通用解析器拒绝夹带说明、不完整围栏、重复键及非有限数值；遇到此类错误，应检查模型的结构化输出配置，不得截取片段或静默取最后一个字段（见 `rules/AI_IMPORT.md` §3）。
6. **兼容层不是新入口**：`main.py` 已组件化（装配 + 兼容层）。新增领域逻辑放 `mathbank/`，路由写进对应域 `*_api.py`；兼容层约定见 `rules/ARCHITECTURE.md` §5。
7. **浏览器与原生专项不在 CI**（见本文 §4）。
8. **Windows 3.10 的 Pillow 12.3.0** 仍有已知解码漏洞（见本文 §3）。
