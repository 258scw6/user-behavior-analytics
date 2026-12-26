# 流析 · 基于大数据的用户行为分析系统

> 大数据综合实训 · 第 03 题：**基于大数据的用户行为分析系统**  
> 任务书给定的可验收成果：**按日统计活跃用户，验证去重规则**。

一个可以在普通笔记本上离线运行、可以独立复算的本地大数据分析项目：把合成的用户行为原始日志，经过清洗、事件级去重、按 Asia/Shanghai 自然日聚合，变成可审计的数仓表和一张能筛选、能导出的可视化驾驶舱。

![百万事件驾驶舱总览](docs/evidence/screenshots/dashboard_overview_1m.png)

## 当前状态：v1.0.0 已跑通

| 检查 | 结果 |
|---|---|
| 默认演示数据 | 100 万条基础有效事件 → 原始 CSV **1,074,000** 行、55.70 MB |
| 数据质量 | 删除重复 **40,000** 行；拒绝 **34,000** 行；保留有效事件 **1,000,000** 条；覆盖 8,000 名合成用户、12 个自然日（2026-10-12 至 2026-10-23） |
| 最终演示运行 | `20261226T055442Z-d6502b8c`；实际处理耗时 **2.347 s**（本机一次完整 demo） |
| 独立复核 | 标准库 Python 重新扫描原始 CSV，重算结果与导出物、DuckDB 数仓全部一致：**passed** |
| 自动化测试 | `unittest` **24 项全部通过**；真实 Chromium 浏览器烟雾测试 **passed**，0 个控制台/页面错误 |
| 默认演示核心结论 | 区间日均 DAU **7,856**（四舍五入）、峰值 **7,889**（2026-10-18，周日）、最低 7,805（2026-10-20） |

> 本项目只使用程序合成数据，不含任何真实个人信息。

## 一键运行

环境要求：Windows 10/11，Python 3.12 或以上（实测 Python 3.14.6）。唯一运行时第三方依赖是 DuckDB 2.0.1；时区转换在 DuckDB SQL 内完成，不需要额外的 Python 时区包。

```powershell
cd D:\实训\user-behavior-analytics

# 首次安装（本机工作区已经准备好 .venv，可直接跳过安装）
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 1) 生成 100 万条有效基础事件的合成日志，并跑完整链路
.\.venv\Scripts\python.exe app.py demo

# 2) 启动本地驾驶舱，浏览器打开 http://127.0.0.1:8000/
.\.venv\Scripts\python.exe app.py serve

# 3) 另开终端：用独立 Python 逻辑重算并核对 CSV、JSON 与 DuckDB
.\.venv\Scripts\python.exe app.py verify

# 4) 运行全部自动化测试
.\.venv\Scripts\python.exe app.py test
```

停止服务：在运行 `serve` 的窗口按 `Ctrl+C`。服务默认只监听 `127.0.0.1`，不向外部网络开放。

如果本机 Python 的 `venv` 组件不可用，也可以使用 `uv`：

```powershell
uv venv .venv --python D:\python\python.exe
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
```

## 它解决什么问题

| 项目 | 内容 |
|---|---|
| 目标用户 | 需要复核日活指标的数据分析/运营分析人员；验收时可按运行说明复跑 |
| 输入 | UTF-8 CSV：`event_id,user_id,event_type,event_time,channel`，全部合成 |
| 核心口径 | **DAU = 某 Asia/Shanghai 自然日内有效事件的不同 `user_id` 数**；同日多个事件只算一次，同一用户跨日分别计入 |
| 输出 | DuckDB 分层表；`dau_daily.csv`；`data_quality.json`；`rejected_events.csv`；`run_summary.json`；本地 Web 驾驶舱 |
| 不做什么 | 不采集真实埋点，不搭 Hadoop/Spark/Flink 集群，不做实时流、登录鉴权、用户画像或留存漏斗 |

### 三层去重口径（易混淆，必须分清）

1. **事件级去重**：规范化后的同一 `event_id` 只保留文件顺序中的第一条；后续行记 `duplicate_rows_removed`。内容不同但 ID 相同会额外计入 `conflicting_event_ids`。
2. **用户级指标去重**：汇总 DAU 时对 `user_id` 做 `COUNT(DISTINCT)`，因此同一用户同日产生多个不同事件仍只计一个活跃用户。
3. **维度不可相加**：事件类型、渠道、小时的用户数不能直接求和当 DAU；前端构成图只展示事件量占比。日期筛选后 KPI 与逐日表均由同一份日聚合重新汇总。

### 清洗规则与拒绝原因

先去首尾空白，`user_id` 转大写，`event_type` 转小写，渠道未知归为 `unknown`。先做事件去重，再按以下优先级每条至多归入一个拒绝原因：

| 优先级 | 原因 | 例子 |
|---:|---|---|
| 1 | `missing_required` | `event_id` 或 `user_id` 为空 |
| 2 | `invalid_user_id` | `robot_01`、`SYS0001`，以及不符合 `^U[0-9]{6}$` 的系统/测试样式账号 |
| 3 | `invalid_event_type` | `ghost_event`，合法值为 `view/search/click/favorite/share/submit` |
| 4 | `invalid_timestamp` | `2026-02-30T10:00:00Z`、无时区标识的时间字符串 |
| 5 | `out_of_window` | 转成 Asia/Shanghai 本地日期后不在观察窗口内 |

时间必须是带明确时区标识的 ISO-8601 时刻：先转 UTC，再按 UTC+8 取自然日。例如 `2026-10-11T16:00:00Z` 属于 2026-10-12；`2026-10-12T16:30:00Z` 属于 2026-10-13。默认观察窗口为 `[2026-10-12, 2026-10-24)`，窗口内无事件日期也会输出 `dau=0`。

## 命令说明

所有命令在项目根目录执行；`python` 指项目虚拟环境解释器 `.\.venv\Scripts\python.exe`。

| 命令 | 用途 |
|---|---|
| `python app.py demo` | 一键：生成默认 100 万条基础事件的合成日志 → 生成清单 → ETL → 导出 → 写入默认仓库 |
| `python app.py generate --output <csv>` | 只生成可复现的合成 CSV；`--events --days --users --seed --start-date` 均可调，`--*-rate` 可调注入比例 |
| `python app.py run --input <csv>` | 对现有 CSV 执行完整批处理；`--database`、`--output-dir`、`--start-date`、`--days` 可指定 |
| `python app.py serve` | 启动本地驾驶舱；`--port 8001 --database <db>` 可切换端口和仓库 |
| `python app.py verify` | 用独立纯 Python 逐行逻辑重算并核对导出物和数仓；`--input --output-dir --database` 可指定 |
| `python app.py test` | 运行完整 unittest 测试集 |

### 修改条件并复测的示例

下面这条命令把重复比例从默认 4% 提高到 10%、规模缩小为 20 万条，并使用独立仓库与输出目录，不覆盖最终演示：

```powershell
.\.venv\Scripts\python.exe app.py demo `
  --events 200000 --days 14 --seed 7 --duplicate-rate 0.10 `
  --raw data\demo\alt\raw_events.csv `
  --database data\warehouse\alt.duckdb `
  --output-dir data\output\alt

.\.venv\Scripts\python.exe app.py verify `
  --input data\demo\alt\raw_events.csv `
  --database data\warehouse\alt.duckdb `
  --output-dir data\output\alt

.\.venv\Scripts\python.exe app.py serve --database data\warehouse\alt.duckdb --port 8001
```

本仓库的[受控复测记录](docs/process/controlled-retest.md)保留了预测值、实测值与代码缺陷修复前后的浏览器证据。

## 真实运行与复核证据

- [百万事件驾驶舱截图（总览）](docs/evidence/screenshots/dashboard_overview_1m.png)、[整页](docs/evidence/screenshots/dashboard_full_1m.png)、[近 7 日筛选](docs/evidence/screenshots/dashboard_last7_1m.png)、[数据质量](docs/evidence/screenshots/dashboard_quality_1m.png)
- [默认 demo 控制台记录](docs/evidence/demo_console.txt)、[独立复核记录](docs/evidence/verify_console.txt)
- [自动化测试报告](docs/evidence/test-report.md)、[浏览器烟雾测试原始 JSON](docs/evidence/ui_smoke_report.json)
- [本地规模实测表](docs/evidence/benchmark_table.md)、[实测 JSON](docs/evidence/benchmark_results.json)
- [独立复核的原始 JSON（运行产物目录）](data/output/demo/verification_report.json)

### 实测性能（本机真实运行，不是估算）

环境：AMD Ryzen 9 7845HX（24 个逻辑处理器）、15.2 GiB RAM、Windows 11、Python 3.14.6、DuckDB 2.0.1。每档规模完整 ETL 重复 3 次，计时为实际墙钟时间，热缓存。

| 基础有效事件 | 原始 CSV 行数 | 原始 MB | ETL 中位耗时 | 原始行/秒（中位） | 独立 Python 复核 |
|---:|---:|---:|---:|---:|---|
| 100,000 | 107,400 | 5.57 | 0.640 s | 167,812 | 0.413 s，passed |
| 500,000 | 537,000 | 27.85 | 1.391 s | 386,053 | 1.927 s，passed |
| 1,000,000 | 1,074,000 | 55.70 | 2.308 s | 465,338 | 4.068 s，passed |

ETL 包含读 CSV、建表、清洗、去重、拒绝归类、四张日聚合表、暂存导出、运行记录与原子发布。生成 CSV 的时间单列在 benchmark JSON 中。DuckDB 向量化 SQL 路径比纯 Python 逐行复核更快；后者保留为独立交叉校验，不用于在线服务。只测了这一台机器，不外推到其他硬件；DuckDB 数据库包含原始层与审计明细，所以文件大于原始 CSV。

## 项目结构

```text
user-behavior-analytics/
├─ app.py                     # 命令行入口
├─ requirements.txt           # 运行时依赖（仅 DuckDB 1 项，版本固定）
├─ requirements-dev.txt       # 可选：Playwright 浏览器证据脚本
├─ src/uba/
│  ├─ generator.py            # 可复现合成日志 + 比例可控的脏数据注入
│  ├─ pipeline.py             # DuckDB 批处理：原始→规范化→去重→拒绝/事实→聚合→导出
│  ├─ service.py              # 只读查询层：把最新运行的数仓读成驾驶舱数据
│  ├─ server.py               # 标准库 ThreadingHTTPServer，允许列表静态资源 + JSON API
│  ├─ verifier.py             # 独立纯 Python 重算与交叉核对
│  ├─ cli.py                  # generate / run / demo / serve / verify / test
│  └─ web/                    # 离线前端：原生 HTML/CSS/JS + SVG 图表，无 CDN
├─ tests/                     # 24 个 unittest 用例
├─ scripts/
│  ├─ benchmark.py            # 可重复的本地规模实测
│  └─ ui_smoke.py             # 可选 Playwright 真浏览器交互与截图
├─ data/
│  ├─ sample/                 # 可分享的小样例（10,000 基础事件）
│  ├─ demo/                   # 默认演示原始日志（生成物，Git 忽略）
│  ├─ warehouse/              # DuckDB 仓库（生成物，Git 忽略）
│  ├─ output/                 # 导出物与复核报告（生成物，Git 忽略）
│  └─ benchmarks/             # 规模实测数据（生成物，Git 忽略）
├─ examples/sample_run/       # 小样例真实运行产物，随仓库分享
└─ docs/
   ├─ 00-requirements.md      # 可检验的需求与验收条件
   ├─ 01-overall-design.md    # 总体设计
   ├─ 02-detailed-design.md   # 详细设计
   ├─ process/                # 进度、AI 协作、决策与受控复测记录
   └─ evidence/               # 实测结果、测试报告与真实截图
```

## 技术取舍

- **DuckDB 而非 Spark/Hadoop**：任务书允许本地离线方案；单机百万行只需数秒，无需集群运维，且 SQL 窗口函数、事务和列式扫描足以演示大数据批处理关键概念。代价是数据规模超出单机内存/磁盘时不可用，本项目不宣称分布式能力。
- **DuckDB SQL 向量化处理而非逐行 Python**：规范化、去重、聚合在引擎内集合运算；实测中位 ETL 2.308 s（12天窗口）。代价是依赖 DuckDB 引擎，因此另写纯 Python 复核器降低“同一种实现自己证明自己”的风险。
- **标准库 HTTP + 原生 SVG/JS**：没有重型前端构建或外网 CDN，离线即可演示；代价是图表交互需要自己维护少量代码，已用真浏览器自动化覆盖。
- **合成数据而非真实埋点**：无隐私与授权风险，种子可复现，注入比例可控，便于精确验证质量规则；结论只用于方法实训，不能当作真实产品运营结论。

## 文档索引

| 文档 | 内容 |
|---|---|
| [需求规格说明书](docs/00-requirements.md) | 用户、输入输出、FR/NFR、数据字典、清洗口径、验收条件、范围边界 |
| [总体设计](docs/01-overall-design.md) | 目标与约束、架构、模块边界、数据流、技术选型、风险与验收 |
| [详细设计](docs/02-detailed-design.md) | 数仓表结构、SQL 处理步骤、去重/时区算法、API/前端、异常与复核设计 |
| [测试与实测报告](docs/evidence/test-report.md) | 环境、24 个用例结果、独立复核、浏览器交互、性能与质量实测、缺陷复测 |
| [项目进度与任务板](docs/process/progress.md) | 实际里程碑、阻碍、下一步、待人工确认事项 |
| [AI 协作方案比较与决策记录](docs/process/ai-collaboration.md) | 两种方案及取舍、模型/工具/分工、两次以上真实决策与验证 |
| [受控复测记录](docs/process/controlled-retest.md) | 改变重复比例等条件后的预测/实测；浏览器发现缺陷后的修复与复测 |

> 课程实训报告正文尚未编写，等待用户明确指示后再依据本仓库真实证据完成；本仓库没有虚构个人姓名、学号、截图或独立完成声明。
