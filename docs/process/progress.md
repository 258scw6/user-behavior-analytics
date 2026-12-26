# 项目进度、任务板与真实过程记录

> 实际执行日：2026-12-26（Asia/Shanghai）  
> 任务书原定实训安排为 2026-10-12 至 10-23；以下是本次实际实施的真实时间，不把当前工作伪造成过去十天逐日完成。若后续报告需按学校模板日期叙述，应另行如实说明。
>
> 阅读提示：M0～M11 是早期版本（9月1日起30天的演示数据）的真实过程，M11后曾作为提交候选；应用户最终要求，M12把默认数据窗口统一改为 **2026-10-12至10-23（12天）**并重建最终仓库、截图与证据。因此对最终提交的10月数据，数字以 [测试报告](../evidence/test-report.md) 与 `docs/evidence` 最新文件为准；历史记录保留不改。

## 1. 里程碑与实际产出

| 实际时间（约） | 里程碑 | 实际工作与结果 | 证据 |
|---|---|---|---|
| 08:27–08:34 | M0 要求读取与立项 | 读取任务书嵌套题目表与报告模板；确认模板 `.doc` 文件尾截断，工作副本补零后只读转换成功、原文件未改；选题 03，冻结功能/非功能需求与验收条件；建立本地 Git | [需求规格](../00-requirements.md)、首提交 `f85f538` |
| 08:34–08:52 | M1 生成→ETL→指标→质量初版 | 实现确定性合成器、DuckDB 分层清洗/去重/拒绝/聚合、导出；首轮测试陆续转绿；初版生成器权重采样很慢，真实 benchmark 发现瓶颈 | 初版日志 [generator_optimization_initial_benchmark.txt](../evidence/generator_optimization_initial_benchmark.txt) |
| 08:52–08:56 | M2 生成器优化与基准 | 将每样本重建权重的 `random.choices` 改为预计算CDF+二分；100万生成198.888s→数秒；三档 ETL 实测开始成形 | [受控复测B](controlled-retest.md) |
| 08:56–09:03 | M3 可视化与真浏览器首测 | 原生 SVG 驾驶舱上线；Playwright 初始加载、KPI、提示、近7日通过；自定义日期首次失败，记录 `NaN`/0行/页面错误；根因与修复后复测全过 | [UI原始报告](../evidence/ui_smoke_report.json)、[受控复测C](controlled-retest.md) |
| 09:03–09:04 | M4 独立复审与必填口径修复 | 第2轮独立复审指出 `event_type/event_time` 空值优先级的测试盲点；pipeline/verifier 同修为四必填字段缺失，新增空类型/空时间回归；生产依赖只保留 DuckDB 并在无 tzdata 干净venv复验 | [第2轮复审](ai-review-round2.md)、测试 |
| 09:04:18–09:04:19 | M5 核心版本落库 | Git 提交生成器 `d759fe9`、批处理 `fb958fa`、独立复核器 `70d5e5f`（实际提交时间以git为准） | [git-history.txt](../evidence/git-history.txt) |
| 09:05–09:07 | M6 复审发布一致性修复与基准复跑 | 暂存导出→单事务提交→os.replace；service只读快照事务；新增导出故障回滚测试；raw改WITH ORDINALITY；健康/质量明确全量口径；最终基准复跑全部passed | 提交 `13313be`；[benchmark_console.txt](../evidence/benchmark_console.txt)、[benchmark_results.json](../evidence/benchmark_results.json) |
| 09:08 | M7 百万演示与独立复核（早期9月版） | 当时代码生成并运行默认100万，run `20261226T010758Z-ccd51ea3`；该记录后被M12的10月最终运行取代 | 过程历史，当前证据见M12 |
| 09:09 | M8 最终真实浏览器复测 | 对最终仓库/静态代码重跑真实Chromium：初始/近7日/自定义/导出/全量标签/导航均过，console/page errors=0；重拍全部截图 | [ui_smoke_report.json](../evidence/ui_smoke_report.json)、[截图](../evidence/screenshots/dashboard_overview_1m.png) |
| 09:10 | M9 最终测试日志 | `python app.py test` 真跑：**Ran 24 tests in 2.591s — OK**；包括新增原子回滚测试 | [test-output.txt](../evidence/test-output.txt) |
| 09:11 | M10 关键改动与文档化 | 仪表盘/CLI提交 `57ee40c`；关键UI修复独立提交 `771ae73`（父提交保留缺陷快照，真实5增3删diff）；补全设计/测试/AI/受控复测/README/样例 | [测试与实测报告](../evidence/test-report.md)、`git show 771ae73` |
| 13:39–13:40 | M11 按最终提交要求精简界面底部 | 用户确认无需答辩、只交八类材料后，应用户要求移除侧栏底部“v1.0.0 / Python · DuckDB”和主区域底部“成功运行 run_id / 版本·环境·耗时·哈希”四个部分；真实 Chromium 复测与24项自动测试通过，截图与日志刷新；提交 `cd0d700` | `ui_smoke_report.json` 的 `footer_metadata_removed=true`、新截图、新 `test-output.txt` |
| 13:54–13:57 | M12 按用户要求把默认数据改为10月实训窗口 | 生成器、pipeline、CLI、benchmark和浏览器脚本默认窗口统一为 **2026-10-12 起12天（至10-23）**；重建干净百万仓库、样例与受控复测；独立复核passed；24项测试2.560s OK；Chromium真实复测passed（默认12天/近7日/自定义10-14～10-20共7行导出）；截图与全部报告数字刷新为10月；提交 `cd9d91f` | 最终run `20261226T055442Z-d6502b8c`、`demo_console.txt`、`verify_console.txt`、`ui_smoke_report.json`、`benchmark_results.json`、`test-report.md` |

## 2. 本地任务板（最终状态）

| 编号 | 工作项 | 状态 | 验收/证据 |
|---|---|---|---|
| R-01 | 任务书/模板要求梳理、选题与边界 | 已完成 | 需求文档、报告正文未写（待用户） |
| G-01 | 可复现合成日志、固定注入比例、清单 | 已完成 | 5个生成器测试；样例 CSV/manifest |
| P-01 | 输入校验、规范化、去重/冲突、五类拒绝 | 已完成 | pipeline 8项集成/指标测试 |
| P-02 | 日活/事件类型/渠道/小时集市与导出 | 已完成 | 行数守恒、三维度总和、逐日表对照 |
| P-03 | 故障回滚/原子发布/只读快照/顺序契约 | 已完成 | `13313be`、24th test、独立复审确认 |
| V-01 | 独立 Python 重算+导出/DB交叉核对 | 已完成 | verifier 4项；最终百万报告 passed |
| W-01 | 离线驾驶舱、筛选、tooltip、CSV导出 | 已完成 | Chromium真实交互 passed、4张截图 |
| W-02 | 真实日期缺陷修复与标签澄清 | 已完成 | `771ae73`、复测C、全量标签断言 |
| B-01 | 三档规模真实基准、生成器优化前后 | 已完成 | benchmark JSON/表/初版日志/复测B |
| D-01 | 总体设计、详细设计、需求 | 已完成 | `docs/00`～`02` |
| Q-01 | unittest 24项、CLI/HTTP/独立复核 | 已完成 | 最终 `test-output.txt` |
| D-02 | 小样例可分享运行产物 | 已完成 | `data/sample/`、`examples/sample_run/` |
| R-02 | 实训报告正文/个人体会/姓名学号等 | **未开始，等用户指示** | 模板要求3000字以上，体会1500字以上；不能虚构个人经历 |
| H-01 | 答辩演练/教师现场问答 | **不适用** | 用户已明确本项目不需要答辩，最终只交八类材料 |
| H-02 | 个人分工、体会、姓名学号等报告内容 | **由用户本人确认** | AI只提供写作指引，不编造个人经历，不冒充本人独立提交声明 |

## 3. 实际阻碍与处理

| 阻碍 | 实际处理 | 结果/教训 |
|---|---|---|
| 报告模板 `.doc` 转换报 compound-file header 截断 | 复制到工作区，补零到512字节倍数后 document_convert 成功；原文件保持不动 | 成功读取模板正文/要求；工作副本仅留作参考，不进入交付项目 |
| 系统 `python -m venv` ensurepip 报错、uv默认缓存目录无权限 | 用 uv 在工作区缓存创建独立venv；依赖版本锁定 | 项目 `.venv` 可用；README也给uv备选 |
| Git不在PATH | 在已安装 GitHub Desktop 目录定位自带 `git.exe` 2.47.3 | 成功初始化/提交/打标签，未安装系统软件 |
| headless Edge/Chromium在受限沙箱内mojo/缓存拒绝访问 | 使用已缓存 Chromium，经会话审批以更宽权限执行真实页面渲染/Playwright | 取得真实截图与交互报告；非用假数据画图 |
| 生成器100万生成198.888s过慢 | 实测锁定权重采样开销；改CDF+bisect，同规模约40×加速 | 真实性能取舍；优化前后均留证 |
| 初次自定义日期页面报NaN | 真浏览器暴露，根因数值clamp误用于ISO字符串；改字典序限幅并复测 | 关键修复独立commit `771ae73`；测试通过不代表界面无bug |
| 首版测试漏掉空event_type/event_time优先级 | 独立复审指出；SQL与独立Python同修，补回归，第二轮复审确认 | 共用规则在两处复制时更需独立断言/评审 |
| COMMIT早于summary/导出，页面可能旧质量配新日表 | 暂存导出→事务内回填→单COMMIT→os.replace；service快照事务；故障回滚测试 | 不能只保证“最终成功时一致”，也要考虑读取并发/失败窗口 |

## 4. 下一步（等用户指示）

1. 用户先验收工程：可打开当前本地服务 `http://127.0.0.1:8000/`（如后台进程已结束，用 `.\.venv\Scripts\python.exe app.py serve` 重启），查看 [README](../../README.md) 与[驾驶舱截图](../evidence/screenshots/dashboard_overview_1m.png)。
2. 用户可自行运行 `app.py verify`、`app.py test`、`git log --oneline --decorate`，确认版本 `v1.0.0` 与证据。
3. **之后再按用户指示编写实训报告**：依据报告模板的封面、实训目的/内容/小结/参考文献等章节；至少3000字、体会1500字以上、宋体小四1.5倍行距等格式；报告应附任务书首页。个人姓名/学号/本人分工/体会/独立改动须由用户本人确认，不以AI包办或虚构。
4. 若用户选择亲自完成一项关键改动，可从待改进项中选（例如给前端质量面板补按日质量范围、再补自动化断言），按其本人实际 diff/测试/解释记录，不把本次AI提交冒充其独立完成。
