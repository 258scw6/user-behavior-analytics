# 测试与实测报告

> 项目：基于大数据的用户行为分析系统 v1.0.0  
> 实际测试日期：2026-12-26（Asia/Shanghai）  
> 原始测试输出：[test-output.txt](test-output.txt)  
> 说明：以下均是真实执行结果；测试断言检查的是可复算数值、行数与响应，不是“页面上有字”。

## 1. 测试环境

| 项目 | 实际值 |
|---|---|
| 设备 | AMD Ryzen 9 7845HX，12 核 24 逻辑处理器，15.2 GiB 内存，本地磁盘 |
| 操作系统 | Windows 11，版本 10.0.26300 |
| Python | 3.14.6（项目 `.venv`） |
| DuckDB | 2.0.1（`requirements.txt` 固定） |
| 浏览器证据 | Chromium for Testing 148.0.7778.96（Playwright 1.66.1，可选开发依赖） |
| 默认数据库 | `data/warehouse/uba.duckdb`，最新运行 `20261226T055442Z-d6502b8c`（2026-10-12 至 2026-10-23，12 个自然日） |
| 默认原始日志 | `data/demo/raw_events.csv`，SHA-256 `e72cc85b741d078267310fbb50f828623c13a5c20c377057326ed3c77904d500` |

复现命令（项目根目录，PowerShell）：

```powershell
.\.venv\Scripts\python.exe app.py test
.\.venv\Scripts\python.exe app.py verify
```

`app.py test` 实际转调：`python -m unittest discover -s tests -t . -v`。

## 2. 自动化测试结果

**最终实际结果：Ran 24 tests in 2.560s — OK。** 失败 0、错误 0、跳过 0；原始日志落盘时间晚于最终代码与最终10月演示运行（含底部元数据移除及默认数据窗口改为2026-10-12～10-23后的复测）。

| 模块 | 用例数 | 作用 |
|---|---:|---|
| `tests.test_generator` | 5 | 同种子字节级复现、注入计数可观测、不同种子变化、零注入干净数据、非法参数拒绝 |
| `tests.test_pipeline` | 8 | DAU 口径、时区边界、重复/冲突、清洗优先级、端到端行数守恒与导出、重跑幂等与历史、非法输入、导出故障整事务回滚 |
| `tests.test_verifier` | 4 | 纯 Python 重算对账、手工边界规则对账、篡改导出会被抓出、缺失产物报错 |
| `tests.test_web` | 3 | HTML/CSS/JS/健康接口（并断言底部版本/运行元数据元素已移除）、Dashboard payload 与 DuckDB 表逐项一致且三维度事件量和守恒、404/503 |
| `tests.test_cli` | 4 | demo/generate/run 实际流程、确定性 manifest、错误退出码与信息、版本 |
| **合计** | **24** | **全部通过** |

### 2.1 可执行断言清单

| 测试文件 | 实际用例（unittest 方法名） | 关键断言/输入 → 期望 |
|---|---|---|
| `test_generator.py` | `test_same_seed_is_byte_for_byte_reproducible` | 同参数两次 CSV `read_bytes()` 相等；实际 SHA-256 等于 manifest；行数等于 `raw_rows` |
| 同上 | `test_injected_counts_are_exact_and_observable_in_csv` | 4,000 基础事件的实际 CSV 重复副本、空 ID、空用户、未知类型、坏时间数量逐类等于清单注入数 |
| 同上 | `test_different_seed_changes_payload` | seed 1 vs 2 哈希不同，防止“固定返回同一文件”式假复现 |
| 同上 | `test_zero_injection_rates_gives_only_clean_unique_base_events` | 各注入比例为 0 时恰 25 行、25 个唯一 ID、无用户非法 |
| 同上 | `test_invalid_parameters_raise_generator_error` | events/days/users=0、负比例、比例和>1 均 `GeneratorError` |
| `test_pipeline.py` | `test_dau_is_distinct_user_per_day_cross_day_counts_again_and_empty_day_is_zero` | 同用户同日3个不同事件 + 另一用户→DAU 2、事件4；跨日再各计；空白日 `dau=0,event=0,ratio=0.0` |
| 同上 | `test_timezone_boundaries_are_shanghai_local_days_and_facts_store_utc` | `08-31T16:00:00Z` 入09-01；`09-01T15:59:59Z` 属09-01；`09-01T16:00:00Z` 属09-02；`09-02T15:59:59Z` 属09-02；`09-02T16:00:00Z` 出窗；无时区拒绝；事实表 UTC 时刻/本地小时正确 |
| 同上 | `test_duplicate_event_id_keeps_first_row_and_reports_conflicts` | 7 原始行：删3、重复ID3、冲突2、拒1、有效3；E2 保留首条 U2/search，不采用后条 U3/click；首条 E4 非法后同ID合法仍不入事实 |
| 同上 | `test_cleaning_normalisation_rejection_priority_and_audit_table` | 14 行覆盖大小写/空白/未知渠道归并、五类原因精确数量、多缺陷优先级（missing→user→type→time→window）；含 `event_type` 为空、`event_time` 为空也优先归 `missing_required` 的回归断言；每条拒绝表的原始行号对应预期原因；三条有效事实规范化值正确 |
| 同上 | `test_full_run_matches_generator_expectations_and_conserves_rows` | 600 基础事件小规模全链路：实际质量逐项等于 manifest 预测；两种条件行数恒等；4 个产出文件存在；日表/事件类型/渠道/小时事件量总和均等于有效事件；事实表 ID 唯一；导出质量与 summary 一致 |
| 同上 | `test_rerun_keeps_history_but_business_result_is_idempotent` | 同输入同库运行两次：`run_id` 不同、质量除 run_id 外相等、日活 CSV 字节相等、`pipeline_runs` 两条、business 表不重复累积 |
| 同上 | `test_invalid_inputs_fail_cleanly` | 缺文件、缺列、仅表头、days=0、坏日期、全部非法→明确异常，不返回成功 |
| 同上 | `test_failed_export_rolls_back_marts_and_leaves_previous_run_visible` | 先成功运行一次，再模拟暂存导出抛 IO 错误：事务整体回滚，运行历史仍只有上一版、summary 非空、上一版日表 CSV 字节未变、无 `.staging-*` 残留，证明半成品不会替换旧结果 |
| `test_verifier.py` | `test_python_recalculation_agrees_with_pipeline_exports_and_database` | 500 基础事件：独立 Python 重算与导出/DB 全部一致，5 个 check 均 passed，输入哈希一致 |
| 同上 | `test_python_rules_match_timezone_dedup_and_priority_on_handcrafted_rows` | 11 行手工混样（含 `event_type/event_time` 空值）：独立 Python 与 SQL 路径在删重2、冲突1、拒绝5、有效4、各原因计数、每日 DAU/事件上全部一致 |
| 同上 | `test_tampered_export_is_detected` | 把导出的首日 DAU +1 → verifier 必须 failed 并指出 CSV `.dau` 差异；未改 DB 的对照仍 passed，证明非恒真 |
| 同上 | `test_missing_artifacts_raise_verification_error` | 缺导出/缺原始文件→`VerificationError`，不伪造通过 |
| `test_web.py` | `test_static_assets_and_health_are_served_locally` | `/` 200 HTML 含标题/脚本引用与 CSP，且不含 `.sidebar-foot/#footerRun/#footerMeta/#navVersion` 底部元数据；CSS/JS/SVG 200 与 MIME；`/api/health` 200 且 run_id/days 对应实际运行 |
| 同上 | `test_dashboard_payload_matches_duckdb_marts_and_conservation` | API 5 天；meta 版本/窗口/时区；daily、daily_event_types、daily_channels、daily_hourly 各自 event 总数=有效事件；SQL 直查日表逐行等于 payload daily；quality 一致 |
| 同上 | `test_unknown_path_is_404_and_missing_database_is_503` | `/nope`、静态路径遍历均404；无仓库读服务抛 `WarehouseNotReady`，HTTP `/api/dashboard` 503 且 `not_ready` |
| `test_cli.py` | `test_demo_generate_and_run_work_from_cli` | CLI demo 实际写 raw/manifest/四类产出；summary status success、有效300；run 重跑返回0并打印运行ID |
| 同上 | `test_generate_is_deterministic_and_manifest_is_written` | 两次 CLI generate 输出字节一致并写 manifest |
| 同上 | `test_errors_return_nonzero_with_actionable_messages` | 非法事件数、缺失输入、未就绪 serve→返回1，错误含 events/不存在/demo 信息 |
| 同上 | `test_version_string` | 版本常量 `1.0.0` |

### 2.2 测试的独立性边界

- 测试使用自己临时创建的合成 CSV 和临时 DB，不依赖已生成的百万演示产物，保证断言可重复；测试临时目录在项目 `.tmp/tests`，结束后清理。
- 默认 `unittest` 不启动外部浏览器；浏览器交互由可选 `scripts/ui_smoke.py` 单独验证，见第 4 节。这个边界如实说明：**24 项数不含 Playwright 检查**。
- 单元测试是代码级证据，不是覆盖率100%证明；未测试真实生产流量、故障注入恢复、Safari/Firefox/移动端。

## 3. 默认百万演示实测质量

运行命令：`.\.venv\Scripts\python.exe app.py demo`；默认数据窗口为 **2026-10-12 至 2026-10-23（12 个自然日，上海时区）**。运行 ID `20261226T055442Z-d6502b8c`；实际完整处理耗时 **2.347 s**（本机，含暂存导出与运行记录；代码与数据为最终版）。控制台原始文本见[demo_console.txt](demo_console.txt)，独立复核见[verify_console.txt](verify_console.txt)。

| 质量指标 | 实际值 | 解释 |
|---|---:|---|
| 基础有效事件（生成参数） | 1,000,000 | 全部唯一 ID、合法时间/用户/类型 |
| 原始 CSV 行数 | 1,074,000 | 基础+40,000重复副本+34,000脏记录；55.70 MB |
| 完全重复删除行 | 40,000（占原始 3.72%） | 每个重复 ID 恰多一行；涉及 40,000 个重复 ID |
| 判定内容冲突的 ID | 0 | 合成重复均为完全相同的载荷；冲突场景由单测/手工数据覆盖 |
| 拒绝：必填字段缺失 | 10,000 | `event_id`空2,000 + `user_id`空8,000；每条只记一次 |
| 拒绝：用户编号不合法 | 4,000 | 系统/测试样式账号等不符合 `U`+6位数字 |
| 拒绝：事件类型不合法 | 7,000 | 未知行为名 |
| 拒绝：时间戳不合法 | 9,000 | 无时区/不存在日期/无法解析 |
| 拒绝：超出窗口 | 4,000 | 按上海本地日期在窗口外 |
| 拒绝合计 | 34,000（占原始 3.17%） | 五类互斥，和等于总数 |
| 有效事件 | 1,000,000（占原始 **93.11%**） | 1,000,000 / 1,074,000 = 93.1080% → 93.11% |
| 覆盖有效用户 | 8,000 | 合成用户池全部至少有一次有效行为 |
| 活跃自然日 | 12 | 2026-10-12～10-23，与任务书实训周期一致 |
| 日活平均值 | 7,856.17 | 94,274 用户日 ÷ 12 天，按日 DAU 算术平均；页面四舍五入 7,856 |
| 峰值 DAU | 7,889 | 2026-10-18（周日），当日有效事件 92,965、事件/活跃用户日 11.78 |
| 谷值 DAU | 7,805 | 2026-10-20（周二），当日有效事件 78,856、事件/活跃用户日 10.10 |
| 区间有效事件求和 | 1,000,000 | 与事实表/四张日聚合事件量和一致 |
| 区间 DAU 日值求和 | 94,274 | 是12天“用户日”总和，不是去重总用户数；总覆盖用户是 8,000 |

**行数守恒**：`1,074,000 = 40,000（重复）+ 34,000（拒绝）+ 1,000,000（有效）`。页面的“数据有效占比”分母是原始总记录，因此为 93.11%，不是 96.7% 或 100%。质量结论只针对合成数据规则验证，不代表真实产品埋点质量。

### 3.1 真实独立复核

`.\.venv\Scripts\python.exe app.py verify` 对默认 demo 返回码 0，复核报告生成在`data/output/demo/verification_report.json`（该文件属于运行产物，本次提交已清理，运行`demo`和`verify`可重新生成）：

| 检查项 | 结果 |
|---|---|
| `independent_python_recalculation` | passed |
| `row_conservation` | passed |
| `exported_json_matches` | passed |
| `dau_csv_matches` | passed |
| `duckdb_marts_match`（fact/rejected/raw 行数+日表逐行） | passed |
| 复核扫描耗时（最终 benchmark 同规模） | 4.068 s |

这不是调用同一 SQL 再算一遍：verifier 独立逐行读 1,074,000 行原始 CSV、用 Python 字典去重、正则和 datetime 解析、集合按日聚合，再与导出物和数据库相乘对照。具体算法见详细设计第6节；反篡改测试已证明改动导出会被发现。

## 4. 真实浏览器交互实测

工具：Playwright 1.66.1 + 真实 Chromium；脚本 `scripts/ui_smoke.py`；最终报告 [ui_smoke_report.json](ui_smoke_report.json)；页面截图实际来自该次引擎渲染，无手绘数据。

| 检查 | 最终实际结果 |
|---|---|
| 加载与标题 | 通过；`流析 · 用户行为分析驾驶舱｜2026.10.12–2026.10.23` |
| 默认全区间 | `2026.10.12 — 2026.10.23 · 12 个自然日` |
| 初始 KPI 与独立 API 计算结果 | 日均四舍五入、事件量、有效率全部匹配 → true |
| 质量口径标识 | 健康卡标题为“全量数据有效率”、脚注“全量口径 · 不随日期筛选”、质量区说明为全量，默认与近7日下标识均真实可见 → true |
| 底部元数据已移除 | 侧栏的 v1.0.0、Python · DuckDB，以及主区域底部的成功运行 run_id、版本/耗时/哈希整行均不存在于 DOM：`footer_metadata_removed=true`；页面其余交互全部通过，console/page errors 仍为 0 |
| DOM/图表渲染数量 | DAU SVG 1；逐日表 12 行；事件类型图例 6；小时柱24；渠道3；拒绝原因5 |
| 悬浮提示 | visible，包含日活、事件、人均事件；实际样本：2026-10-18 周日，DAU 7,889，有效事件92,965，人均11.78 |
| 近7日预设 | `2026.10.17—10.23 · 7日`；日均7,856、事件595,295、日表7行、高亮“近7日”，与 API 独立计算一致 |
| 自定义 10-14～10-20 | `2026.10.14—10.20 · 7 个自然日` |
| 实际下载文件 | `dau_2026-10-14_2026-10-20.csv`，7 个数据行，日期/DAU/事件数逐行与 API payload 相同 → true；文件 [实际下载CSV](screenshots/exported_dau_2026-10-14_to_2026-10-20.csv) |
| 恢复全部、点击导航 | 回到12天；“数据质量”导航点击后激活 → true；初始导航为“运营总览” → true |
| Console error / Page error | **0 / 0** |
| 最终 report.status | **passed** |

**发现过并已修复的真实缺陷**：首次浏览器运行时，初始加载/近7日通过，但自定义日期后摘要没有变化、下载名 `dau_NaN_NaN.csv`、0行数据、4条页面错误 `iso.replaceAll is not a function`。原因是对日期字符串误用了数值 `Math.min/max` 限幅得到 NaN。修复为 ISO 字符串比较后同脚本复测全部通过，并重新生成了截图中最终版本。完整预测、失败数据、diff与复测见[受控复测记录](../process/controlled-retest.md)复测 C。这个失败记录也说明“单靠后端单测通过”不能证明浏览器交互全对。最终24项测试中的新增项还覆盖了进程内导出失败回滚；浏览器证据仍为独立可选测试。

## 5. 性能与规模实测

原始结果：[benchmark_results.json](benchmark_results.json)、[benchmark_table.md](benchmark_table.md)。脚本 `scripts/benchmark.py` 对每档生成一次原始 CSV，再对该档完整运行 **3 次 ETL**；表中为墙钟中位数，热缓存、同机。未用理论估算代替。

| 基础事件 | 原始行数 | CSV MB | DuckDB MB | 生成耗时（优化后） | ETL 三次（s） | 中位（s） | 原始行/秒（中位） | 有效事件/秒（中位） | 纯 Python 复核（s） |
|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|
| 100,000 | 107,400 | 5.57 | 5.51 | 0.490 s | 0.640 / 0.652 / 0.635 | 0.640 | 167,812 | 156,250 | 0.413，passed |
| 500,000 | 537,000 | 27.85 | 71.26 | 2.391 s | 1.364 / 1.391 / 1.410 | 1.391 | 386,053 | 359,454 | 1.927，passed |
| 1,000,000 | 1,074,000 | 55.70 | 151.51 | 4.728 s | 2.407 / 2.289 / 2.308 | 2.308 | 465,338 | 433,276 | 4.068，passed |

结果分析：

- 规模从10万到100万原始行增大约10倍，ETL中位从0.640 s到2.308 s增约3.61倍；固定开销（打开库、DDL、导出小文件、提交）在小规模占比大，吞吐随规模上升，但**不代表无限线性扩展**。
- DuckDB ETL 100 万中位2.308 s，纯 Python独立复核4.068 s；前者包含数仓写入与导出，后者不写库但执行逐行验证，二者用途不同，不把它包装成严格的同条件算法竞赛。结论仅是：SQL集合路径适合主生产，纯Python适合作为独立校验。
- 生成器初版历史基准需198.888 s生成100万基础事件（30天窗口）；预计算CDF二分采样后最终版在10月12天窗口为4.728 s，约42×量级。两轮窗口参数不同，作为优化量级证据，不宣称严格同条件对照。详见[受控复测B](../process/controlled-retest.md)。
- 单机结果受 CPU/磁盘/杀毒/缓存影响；本报告不保证其他设备完全同速。未测试超过100万的大规模或集群吞吐，不宣称分布式能力。

## 6. 实际执行的受控数据复测

提高重复率至10%、20万基础事件、14天、seed7的独立运行：预测与实际一致，raw 226,800=20,000重复+6,800拒绝+200,000有效，有效率88.18%，有效用户7,988，活跃14天，独立复核passed。详见[受控复测A](../process/controlled-retest.md)及[控制台](controlled_retest_console.txt)/[复核输出](controlled_retest_verify.txt)。此条件实验没有覆盖默认百万结果或最终演示库。

## 7. 证据文件索引

| 类型 | 文件 |
|---|---|
| 自动化测试原始记录 | [test-output.txt](test-output.txt)（24 tests, OK） |
| 默认百万运行 | [demo_console.txt](demo_console.txt) 与 [verify_console.txt](verify_console.txt)；`data/output/demo/run_summary.json`、`data/output/demo/verification_report.json`为运行后生成的文件，本次提交已清理，可通过`demo`/`verify`重建 |
| 独立复核默认运行 | [verify_console.txt](verify_console.txt) |
| 性能 | [benchmark_results.json](benchmark_results.json)、[benchmark_table.md](benchmark_table.md)、[最终benchmark控制台](benchmark_console.txt)、[初版慢生成日志](generator_optimization_initial_benchmark.txt) |
| 浏览器 | [ui_smoke_report.json](ui_smoke_report.json)、[总览截图](screenshots/dashboard_overview_1m.png)、[整页](screenshots/dashboard_full_1m.png)、[近7日](screenshots/dashboard_last7_1m.png)、[质量区](screenshots/dashboard_quality_1m.png) |
| 受控数据复测 | [controlled_retest_console.txt](controlled_retest_console.txt)、[controlled_retest_verify.txt](controlled_retest_verify.txt)、[受控复测叙述](../process/controlled-retest.md) |
| 小样例真实产物 | [examples/sample_run](../../examples/sample_run) 与 [sample_events.csv](../../data/sample/sample_events.csv) |

## 8. 已知限制

- 百万级为本地单机能力，不是分布式大数据平台；超过内存/磁盘的更大规模未验证。
- 数据全为合成，质量结论用于规则与工程演示，不可外推到真实业务数据质量。
- 浏览器自动化仅Chromium 1600×1100与脚本场景，未做其他浏览器/真机/弱网/无障碍全量审计；Playwright不是默认运行时依赖。
- 未实现登录与多用户并发写；本地只读查询默认回环，不应当直接暴露公网。
- 数据库的 marts、run history 与 summary 在同一事务提交，只读页面用同一快照事务；提交后各导出文件用 `os.replace` 逐个原子替换。跨数据库与多个文件的绝对同时切换不是分布式事务，极端的进程/磁盘故障窗口属于低风险边界，本轮未做断电注入测试。
- 报告正文、学生个人独立完成说明与本人反思尚未撰写，不用本测试报告替代实训报告。
