# 受控复测与验证记录

> 实际执行日期：2026-12-26（Asia/Shanghai）  
> 环境：Windows 11、AMD Ryzen 9 7845HX（24 逻辑处理器）、15.2 GiB RAM、Python 3.14.6、DuckDB 2.0.1  
> 原则：先写下可证伪的预测，再实际执行；保留失败、根因、修复与复测，不用事后口径改写预测。

## 复测 A：提高重复比例、缩短窗口后，质量规则是否独立生效

### A1. 改条件前的预测

固定 `seed=7`、基础事件 `200,000` 条、`days=14`、用户池默认 8,000，只把 `duplicate_rate` 从默认 0.04 提高到 **0.10**，其余五类异常比例不动。按生成器公式推断：

- 完全重复副本数 = `round(200000 × 0.10) = 20,000`；
- 五类拒绝中只有与事件数有关的固定注入量，和重复比例无关：missing_required 2,000、invalid_user_id 800、invalid_event_type 1,400、invalid_timestamp 1,800、out_of_window 800，合计 6,800；
- 原始行数应为 `200,000 + 20,000 + 6,800 = 226,800`；
- 基础事件均有效，所以有效事件仍应为 200,000；
- 预测原始数据有效率 = `200000 / 226800 × 100% = 88.18%`；重复行占原始 = `8.82%`；
- 预测若行数守恒成立：`226800 = 20000 + 6800 + 200000`；独立复核应通过。
- `valid_users` 依赖随机抽中哪些用户，无法仅从参数精确推出，作为实测观察项而非硬预测；活跃日应覆盖 14 天。

### A2. 实际命令与实测

```powershell
.\.venv\Scripts\python.exe app.py demo --events 200000 --days 14 --seed 7 --duplicate-rate 0.10 `
  --raw data\demo\alt\raw_events.csv --database data\warehouse\alt.duckdb --output-dir data\output\alt
.\.venv\Scripts\python.exe app.py verify --input data\demo\alt\raw_events.csv `
  --database data\warehouse\alt.duckdb --output-dir data\output\alt
```

实测运行 ID `20261226T010155Z-846d1e0e`，处理耗时 1.211 s。

| 指标 | 改条件后的预测 | 实际 | 是否一致 |
|---|---:|---:|---|
| 原始 CSV 行数 | 226,800 | 226,800 | 是 |
| 完全重复删除 | 20,000 | 20,000 | 是 |
| missing_required | 2,000 | 2,000 | 是 |
| invalid_user_id | 800 | 800 | 是 |
| invalid_event_type | 1,400 | 1,400 | 是 |
| invalid_timestamp | 1,800 | 1,800 | 是 |
| out_of_window | 800 | 800 | 是 |
| 拒绝合计 | 6,800 | 6,800 | 是 |
| 有效事件 | 200,000 | 200,000 | 是 |
| 活跃自然日 | 14 | 14 | 是 |
| 有效用户（观察项） | 未硬预测 | 7,988 | — |
| 数据有效率 | 88.18% | 88.18% | 是 |
| 冲突 ID | 0（无冲突注入） | 0 | 是 |
| 独立复核 | passed | passed（输入/导出/DB 全部一致） | 是 |

结论：重复率上升会同时增加原始行和删除行、拉低有效率，但不会改变有效事件数或错误拒绝为其他原因；实际与公式推断逐项一致。原始输出见[受控运行控制台](../evidence/controlled_retest_console.txt)与[独立复核输出](../evidence/controlled_retest_verify.txt)。此次实验使用独立仓库/输出，不覆盖默认百万演示。

## 复测 B：生成器权重采样优化前后

### B1. 假设与预测

生成器初版对每个事件调用 `random.choices(user_ids, weights=user_weights)`，每次线性重建 8,000 个权重的累计和，是生成阶段的明显开销。预测：预先计算一次 CDF 后改用 `bisect_right` 采样，生成耗时大幅下降；有效/重复/拒绝行数及基准结果应保持一致，固定种子重复运行哈希一致。

### B2. 优化前实测（初版代码）

来源：实际运行日志[初版 benchmark 原始文本](../evidence/generator_optimization_initial_benchmark.txt)。

| 基础事件 | 初版生成耗时 | 初版 ETL 中位耗时 | 初版纯 Python 复核 |
|---:|---:|---:|---:|
| 100,000 | 16.945 s | 0.846 s | 0.426 s, passed |
| 500,000 | 96.739 s | 1.497 s | 2.125 s, passed |
| 1,000,000 | 198.888 s | 2.355 s | 3.908 s, passed |

### B3. 改动

`generator.py` 新增 `_cumulative()`、`_pick(cdf, rng)`：

```python
target = rng.random() * cdf[-1]
index = bisect_right(cdf, target)
```

用户池、事件类型、日期、小时、渠道各只构造一次累计权重；不再在每行调 `random.choices`。随机数仍全部来自以 `seed` 初始化的同一 `random.Random`；改变的是采样算法，所以同一种子在新版内部可复现，但不保证与旧版逐字节相同。

### B4. 优化后复测

来源：[最终 benchmark 结果](../evidence/benchmark_results.json)、[实测表](../evidence/benchmark_table.md)。每档 3 次完整 ETL，均为同机实测。

| 基础事件 | 优化后生成耗时 | 生成提速（约） | 优化后 ETL 中位 | 原始行数 | 独立复核 |
|---:|---:|---:|---:|---:|---|
| 100,000 | 0.478 s | 35× | 0.643 s | 107,400 | passed |
| 500,000 | 2.418 s | 40× | 1.395 s | 537,000 | passed |
| 1,000,000 | 4.947 s | 40× | 2.375 s | 1,074,000 | passed |

补充说明：

- 生成耗时不包含在 ETL 耗时中，两者分别计时，不用总时间模糊各自性能。
- 同一档 3 次 ETL 复用本地 DB/文件缓存，是热缓存结果；不同硬件/冷缓存不保证相同数字。
- 质量计数和独立复核全部通过；ETL 仍以 DuckDB 集合 SQL 为主路径，纯 Python verifier 是较慢但独立的复核路径（最终同轮 100 万时 3.868 s 对 2.375 s；复核不含写库导出，仅作两条实现路径的量级参考）。
- 由这次优化可解释算法取舍：把重复的权重累计从“每个样本 O(用户数)”降为“一次预处理 + 每样本 O(log 用户数)”。若用户池很小，收益会缩小，仍应优先保证可读性。

## 复测 C：真实浏览器发现自定义日期缺陷 → 修复 → 复测

这是任务书“验证一项 AI 建议、修改条件、预测结果并复测”的直接现场证据。测试工具是真实 Chromium（Playwright 1.66.1，可选开发依赖），执行脚本 `scripts/ui_smoke.py`；被测服务是最终百万演示 `http://127.0.0.1:8000`。

### C1. 预测（执行前）

在页面点击“近 7 日”使区间为 2026-09-24～09-30 后，把日期输入改为起始 2026-09-10、结束 2026-09-20。预测：

1. 区间摘要应变为“2026.09.10 — 2026.09.20 · 11 个自然日”，按钮不再有激活预设，逐日表 11 行；
2. 页面 KPI/图表应针对这 11 天重新汇总；
3. 点击“导出当前区间 CSV”应下载 `dau_2026-09-10_2026-09-20.csv`，恰 11 条数据行，逐行与 `/api/dashboard` 对应日期一致；
4. 浏览器控制台与未捕获页面错误应为 0。

### C2. 首次运行：失败证据

首次报告 `status: failed`，关键字段（来自真实工具输出）：

| 检查 | 首次实测 |
|---|---|
| 初始加载/KPI/图表数量 | 全部通过；使用真实百万数据 |
| 悬浮提示 | 可见，例：`2026年9月16日 · 周三｜日活跃用户 7,098｜有效事件数 31,384｜人均事件数 4.42` |
| 近 7 日筛选 | 通过：`2026.09.24 — 2026.09.30 · 7 个自然日`，KPI 与独立按 API 重算一致 |
| 自定义区间 | **失败**：仍显示 `2026.09.24 — 2026.09.30 · 7 个自然日` |
| 下载文件名 | **失败**：`dau_NaN_NaN.csv` |
| 下载数据行数/与 payload 一致 | **失败**：0 行 / false |
| 控制台错误 / 未捕获页面错误 | 0 / **4 条 `iso.replaceAll is not a function`** |

### C3. 根因与关键改动

`onDateInput()` 原先调用通用数值限幅 `clamp(value, lo, hi)`，内部是 `Math.min/Math.max` 并强制转数字；对 `"2026-09-10"` 这类 ISO 字符串转数字得到 `NaN`，使 `state.start/state.end` 变成数字 NaN，随后 `dateDot(NaN)` 调用 `.replaceAll` 抛错，导出文件名也成为 `NaN`。初始加载和“近7日”预设不经过这段代码，所以当时已有的后端测试与初始页面检查全部通过，只有真实修改日期才暴露。

修复（`src/uba/web/app.js`，关键差异）：

```diff
- start = clamp(start, state.minDate, state.maxDate);
- end = clamp(end, state.minDate, state.maxDate);
+ if (start < state.minDate) start = state.minDate;
+ if (start > state.maxDate) start = state.maxDate;
+ if (end < state.minDate) end = state.minDate;
+ if (end > state.maxDate) end = state.maxDate;
- function dateDot(iso) { return iso.replaceAll("-", "."); }
+ function dateDot(iso) { return String(iso).replaceAll("-", "."); }
```

数值 `clamp` 仍保留给坐标/数组索引等真正的数值场景；日期边界改用 ISO 日期的字典序比较。AI 的角色是提出并实施修复、编写真实浏览器预测用例；**没有把“代码看起来正确”当验证通过**，而是以修复后的实际浏览器输出为准。这里没有虚构“学生本人独立发现”，真实归属是本次 AI 辅助实现与测试过程，学生后续需能当面解释该差异。

Git 证据：`git show 771ae73 -- src/uba/web/app.js` 可看到真实差异（修复提交的父提交 `57ee40c` 保留缺陷版本快照）；`git show 771ae73 --stat` 显示该提交只改关键前端文件 5 行增/3 行删。学生答辩前应亲自读懂这两处改动并用自己的话解释“为什么字符串日期不能用数值限幅”。该提交是 AI 辅助完成的，不伪称是学生本人独立提交。

### C4. 修复后复测

同一脚本、同一浏览器、同一百万数据重新执行：

| 检查 | 复测实际 |
|---|---|
| 报告总状态 | **passed** |
| 初始区间与 KPI | `2026.09.01 — 2026.09.30 · 30 个自然日`；均值/事件量/有效率与 API 独立计算一致 |
| 图表/DOM 数量 | DAU SVG 1、日表 30 行、类型图例 6、小时柱 24、渠道 3、拒绝原因 5 |
| 悬停提示 | visible，含日活/事件/人均事件，示例同日同上 |
| 近 7 日 | `2026.09.24 — 2026.09.30 · 7 个自然日`；KPI 日均 7,165、事件 235,094、表 7 行且与 API 一致 |
| 自定义区间 | `2026.09.10 — 2026.09.20 · 11 个自然日` |
| 下载 | `dau_2026-09-10_2026-09-20.csv`，11 个数据行，逐行与 `/api/dashboard` 对应日期一致：**true** |
| 恢复全部 | 回到 `2026.09.01 — 2026.09.30 · 30 个自然日` |
| 质量口径标注 | 初始和近7日筛选下“全量”标签均可见且健康度保持全量值：true；初始导航为“运营总览”、点击后“数据质量”激活：true |
| 控制台错误 / 页面错误 | **0 / 0** |

复测的原始结构化报告见[ui_smoke_report.json](../evidence/ui_smoke_report.json)，截图见[总览](../evidence/screenshots/dashboard_overview_1m.png)、[整页](../evidence/screenshots/dashboard_full_1m.png)、[近7日](../evidence/screenshots/dashboard_last7_1m.png)、[数据质量](../evidence/screenshots/dashboard_quality_1m.png)以及[实际下载的 11 天 CSV](../evidence/screenshots/exported_dau_2026-09-10_to_2026-09-20.csv)。截图来自实际运行页面，没有手绘伪造数字。

### C5. 教训与未覆盖边界

- 后端单测 + AI 自述不能替代端到端浏览器操作；日期/文件下载这类浏览器行为必须实际点击。
- 缺陷影响的是自定义日期筛选后的页面/下载，不影响后端 DuckDB 数仓结果；修复后重新生成了所有页面证据。
- Playwright 是可选开发依赖，不参与 `python app.py test` 的 24 项快速测试；共享项目或重装环境后若要复现浏览器证据，需要按 `requirements-dev.txt` 安装并准备 Chromium。
- 仅测试了 Chromium 桌面 1600×1100 及脚本中触发的布局；未做 Firefox/Safari、移动真机、无障碍读屏或弱网压测，报告不夸大这些结论。
