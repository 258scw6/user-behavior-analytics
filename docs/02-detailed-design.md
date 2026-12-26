# 详细设计

> 项目：基于大数据的用户行为分析系统  
> 版本：v1.0.0  
> 对应：[需求规格](00-requirements.md) · [总体设计](01-overall-design.md)

## 1. 包结构与调用关系

```text
app.py
  └─ uba.cli.main(argv)
       ├─ generate → uba.generator.generate_events()
       ├─ run      → uba.pipeline.run_pipeline()
       ├─ demo     → generate_events() + run_pipeline()
       ├─ verify   → uba.verifier.verify_run()
       ├─ serve    → uba.service.get_health() + uba.server.create_server()
       └─ test     → python -m unittest discover -s tests -t . -v
```

`app.py` 把 `src/` 加入 `sys.path`，不需要安装包即可运行；测试和 benchmark 也通过 `sys.path` 定位源码。运行时唯一第三方导入是 `duckdb`。

## 2. 合成数据生成器

### 2.1 参数与默认值

`GenerationSpec` 是不可变 dataclass，`validate()` 检查天数/事件数/用户池为正、比例在 `[0,1]` 且总和不超过 1。默认：起始 `2026-10-12`、12 天（与任务书实训周期一致）、8000 个用户、200,000 条基础事件（`generate` 默认）；`demo` 把基础事件默认覆盖为 1,000,000。`seed` 默认 20261012。

### 2.2 数据分布

- 用户编号 `U000001..U00NNNN`；每个用户权重来自固定种子的对数正态分布，下限 0.05，形成“少数用户贡献更多行为”的长尾。
- 行为类型与权重：`view 0.42 / search 0.19 / click 0.17 / favorite 0.08 / share 0.07 / submit 0.07`。
- 渠道与权重：`app 0.56 / web 0.29 / mini_program 0.15`。
- 日期权重按星期：周一 0.94、周二 0.97、周三 0.98、周四 1.00、周五 1.07、周六 1.18、周日 1.14。
- 小时权重双峰：午间 12–13 时、晚间 19–22 时较高，凌晨低。小时、分钟、秒分别由同一 `random.Random(seed)` 生成；先按 Asia/Shanghai 本地墙钟构造，再固定减 8 小时格式化为 UTC `...Z`。
- `event_id` 为 `E` + 12 位十进制序号，基础事件全部唯一。

### 2.3 固定比例污染与清单

每类数量用 `round(events × rate)` 独立计算，注入时是**额外写入**的脏记录，基础有效事件保持不变：

| 注入 | 默认比例（每 100 万基础事件） | 预期去向 |
|---|---:|---|
| 完全重复复制基础行 | 4%（40,000） | `duplicate_rows_removed` |
| `event_id` 置空 | 0.2%（2,000） | `missing_required` |
| `user_id` 置空 | 0.8%（8,000） | `missing_required` |
| `user_id` 为 `SYS0001/robot_01/U-1001/U12345` 等 | 0.4%（4,000） | `invalid_user_id` |
| `event_type` 为 `ghost_event/unknown_action` | 0.7%（7,000） | `invalid_event_type` |
| 时间改为不存在日期、`not-a-timestamp` 或无时区字符串 | 0.9%（9,000） | `invalid_timestamp` |
| 早于窗口或晚于窗口的本地区间外时刻 | 0.4%（4,000） | `out_of_window` |

生成顺序：基础事件（遇重复位置先存副本）→ 打乱副本后写完全重复行 → 依次写六类异常行。返回并可选写 `*.manifest.json`，包括参数、原始行数、预期有效/重复/拒绝数、五类拒绝预期、文件字节数与 SHA-256。

### 2.4 生成器性能修正

初版每个基础事件调用 `rng.choices(user_ids, weights=user_weights, k=1)`。`random.choices` 每次调用都会线性累加权重，用户池 8,000、调用数百万次使生成成为瓶颈；初测 100 万基础事件生成需要 198.888 秒。现改为：

1. 种子确定后一次生成权重并计算累计分布 `user_cdf = _cumulative(weights)`；
2. 每个样本取 `target = rng.random() * cdf[-1]`，用 C 实现的 `bisect_right(cdf, target)` 在 O(log n) 查找；
3. 事件类型、日期、小时、渠道也预计算 CDF。

同机最终复测（2026-10-12 起 12 天、100 万基础事件）生成 4.728 秒；固定种子结果仍有字节级哈希校验。该改动只改变采样实现，不改变数据字典、输出格式与业务规则；因随机数消费序列变化，生成结果与旧版不同，不跨生成器版本比较具体数据值。完整前后测见[受控复测](process/controlled-retest.md)。

## 3. 输入校验

`validate_input()` 在连接数据库前检查：

1. 文件存在且是普通文件，否则 `PipelineError("输入 CSV 不存在…")`。
2. 用标准库 `csv` 按 UTF-8（容忍 BOM）读取首行；失败抛 `InputFormatError`。
3. 必需列 `event_id,user_id,event_type,event_time,channel` 必须全部出现，否则列出缺少的列。多余列不会进入后续逻辑。
4. DuckDB `read_csv(... all_varchar=true, parallel=false, nullstr='')` 读取原始文本；空字段变 NULL。读取后原始行数为 0 报错“只有表头，没有数据行”。
5. `start_date` 必须 `YYYY-MM-DD`，`days` 为 `1..3660` 的整数，否则 `PipelineError`。

输入全部先作为 VARCHAR 暂存，防止自动类型推断把坏时间/坏数字静默变 NULL 而无法归因。

## 4. DuckDB 数仓与 SQL 处理

### 4.1 原始表 `raw_events`

| 列 | 类型 | 说明 |
|---|---|---|
| `_row_no` | BIGINT | 读取时的 1 起文件行号，去重与溯源顺序依据 |
| `event_id`, `user_id`, `event_type`, `event_time`, `channel` | VARCHAR | 原始文本，未清洗，可含空值 |

`CREATE OR REPLACE TABLE raw_events AS SELECT CAST(ordinality AS BIGINT) AS _row_no,... FROM read_csv(..., parallel=false) WITH ORDINALITY`。`WITH ORDINALITY` 是 DuckDB 表函数提供的原生 1 起位置列，且单线程扫描保持输入顺序；不依赖无 `ORDER BY` 窗口函数的偶然输出顺序。它保留所有脏数据与重复，不建唯一约束；后续去重按该 `_row_no` 升序确定“文件顺序第一条”。

### 4.2 暂存与规则实现

**stg_normalized**：

- `event_id = NULLIF(trim(raw.event_id),'')`，非空时保留其余字符；
- `user_id = NULLIF(upper(trim(raw.user_id)),'')`；
- `event_type = NULLIF(lower(trim(raw.event_type)),'')`；
- `channel = allowed ? lower(trim(channel)) : 'unknown'`，允许 app/web/mini_program；
- `event_time_text = NULLIF(trim(raw.event_time),'')`；
- `event_ts_utc = TRY_CAST(event_time_text AS TIMESTAMPTZ)`，明确无效时间变 NULL，不静默变成当前时间。

**stg_ranked**：

```sql
CASE WHEN event_id IS NULL THEN 1
     ELSE ROW_NUMBER() OVER (PARTITION BY event_id ORDER BY _row_no)
END AS _id_rank
```

`_id_rank > 1` 的行全部删除并计入重复；首次出现的行才进入有效性分类。首条即使非法也占用该 ID；后续同 ID 合法行仍只按重复处理，不“替补转正”。缺失 ID 的各行 rank=1，各自按 `missing_required` 拒绝。

**stg_classified**：先用 `timezone('Asia/Shanghai', event_ts_utc)` 得本地墙钟 `local_ts`，导出 `event_date` 与 `event_hour`。拒绝原因用单层 `CASE` 按优先级短路：

| 顺序 | 条件 | 原因 |
|---:|---|---|
| 1 | `event_id IS NULL OR user_id IS NULL OR event_type IS NULL OR event_time_text IS NULL`（四个必填字段任一缺失） | `missing_required` |
| 2 | `NOT regexp_matches(user_id, '^U[0-9]{6}$')` | `invalid_user_id` |
| 3 | `event_type IS NULL OR NOT IN (六种合法值)` | `invalid_event_type` |
| 4 | 文本或 `TRY_CAST` 为 NULL，或不匹配带时区 ISO 正则 | `invalid_timestamp` |
| 5 | 本地日期 `< start` 或 `> end` | `out_of_window` |
| 否则 | — | NULL（有效） |

时间正则：`^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,6})?(Z|[+-][0-9]{2}:[0-9]{2})$`。这保证 `TRY_CAST` 不会把缺少时区的时间按运行机器时区误解释。窗口 `[start, start+days)` 等价于 Python 计算 `end = start + days - 1` 后比较本地日期 `start ≤ date ≤ end`。

### 4.3 事实表与拒绝表

**fact_events** 仅收 `_id_rank=1 AND reject_reason IS NULL`：

| 列 | 类型 | 说明 |
|---|---|---|
| `source_row_no` | BIGINT | 原始 CSV 行号 |
| `event_id`, `user_id`, `event_type`, `channel` | VARCHAR | 规范化值 |
| `event_time_utc` | TIMESTAMP | UTC 墙钟；由 `timezone('UTC', timestamptz)` 转无时区 UTC 时间保存 |
| `event_date` | DATE | Asia/Shanghai 自然日 |
| `event_hour` | INTEGER | 本地小时 0–23 |

**rejected_events** 存首条中未通过校验的行：原始行号、规范化字段、原始时间文本、解析出的 UTC 时间（可能空）、渠道、单一 `reject_reason`。重复行不进入拒绝表，仍可在 `raw_events` 里按行号查证。

### 4.4 集市表

**daily_active_users**

```sql
WITH dates AS (
  SELECT CAST(DATE '2026-10-12' + CAST(i AS INTEGER) AS DATE) AS date
  FROM range(30) AS t(i)
),
agg AS (
  SELECT event_date AS date, COUNT(DISTINCT user_id) AS dau, COUNT(*) AS event_count
  FROM fact_events GROUP BY event_date
)
SELECT dates.date, COALESCE(agg.dau,0) AS dau, COALESCE(agg.event_count,0) AS event_count,
       CASE WHEN dau=0 THEN 0.0 ELSE ROUND(event_count::DOUBLE/dau,2) END AS events_per_active_user
FROM dates LEFT JOIN agg USING (date) ORDER BY dates.date;
```

- `dau`：必须 `COUNT(DISTINCT user_id)`；同日多个事件或同用户多渠道只计一次。
- `event_count`：当日有效事件条数。
- `events_per_active_user`：事件数 ÷ 活跃用户数（即事件/活跃用户日），一位业务解释为平均每活跃用户日产生的事件，不代表日人均跨全量用户。
- 日历左连接：无事件日仍出现 `dau=0,event_count=0,ratio=0.0`，保证横轴日期连续。

**daily_event_types**：`date,event_type,event_count,active_users`，按 `(event_date,event_type)` 聚合；`active_users` 是该日该类型内部去重，不可跨类型相加求 DAU。  
**daily_channels**：`date,channel,event_count,active_users`，渠道口径同理。  
**daily_hourly**：`date,hour,event_count`，只用于事件量的小时节奏展示，不把事件当用户。

### 4.5 运行历史 `pipeline_runs`

首次 `CREATE TABLE IF NOT EXISTS`，之后 `INSERT` 追加，不覆盖历史。重要列：`run_id`（UTC 秒级时间 + 随机 8 位十六进制）、`started_at_utc`、`finished_at_utc`、`duration_ms`、`tool_version`、`python_version`、`source_file`、`source_sha256`、`analysis_start/end`、`timezone_name`、`raw_rows`、`duplicate_rows_removed`、`rejected_rows`、`valid_events`、`valid_users`、`active_days`、`summary_json`。服务层取 `summary_json IS NOT NULL ORDER BY started_at_utc DESC, run_id DESC LIMIT 1`。

### 4.6 事务边界与运行时校验

`run_pipeline()` 连接数据库后 `SET TimeZone='UTC'`，`BEGIN TRANSACTION` 内重建原始/暂存/事实/集市并插入运行行。提交前计算：

- `duplicate_rows_removed = count(_id_rank>1)`；
- `duplicate_event_ids = count(distinct event_id among rank>1)`；
- `conflicting_event_ids`：去重前按 ID 分组且组内规范化内容哈希种类数 >1 的组数；
- `rejected_rows` 按原因分组求和；`valid_events` 为 rank=1 且无拒绝原因；
- `valid_users = distinct user_id(fact_events)`；`active_days = count(distinct event_date)`；
- **不变量** `evaluated_rows = raw_rows - duplicate_rows_removed` 必须等于 `rejected_rows + valid_events`；`valid_events` 不能为 0。

**发布顺序（避免“旧质量配新日表”）**：

1. 所有集市 SQL 校验完成后，仍在同一未提交事务内，把 `dau_daily.csv`、可选 `rejected_events.csv`、`data_quality.json`、`run_summary.json` 写入输出目录下的隐藏暂存目录 `.staging-<随机>/`。因此暂存导出用的是本事务的新集市，但旧版本对外文件尚未被覆盖。
2. 计算 `finished_at_utc`、`duration_ms`（`time.perf_counter()` 墙钟，包含读取/ETL/暂存文件写出），把完整 summary JSON 回写 `pipeline_runs`；此时新运行记录与新集市仍处于同一未提交事务中，只读服务看不到半成品。
3. 删除三张暂存表，执行 **一次 `COMMIT`**：新事实、四张日表、运行历史及 summary 同时变为对其他连接可见。若任何异常发生在提交前（包括导出写失败），整个事务 `ROLLBACK`，上一版业务表/导出文件保持原样，暂存目录在 `finally` 清理。
4. 提交后用同一文件系统内的 `os.replace` 将暂存文件逐个原子替换到正式文件名；随后清理空暂存目录。若同目录已有旧文件，要么保留完整旧文件，要么换成完整新文件，不会出现写了一半的 CSV。数据库提交与多个文件替换不是跨介质分布式事务；极小概率的磁盘故障边界在测试报告“已知限制”中如实说明。

`get_dashboard_payload()` 在只读连接内显式 `BEGIN TRANSACTION`，从读取最新完整 summary 开始到四张日表全部查询结束处于同一快照；所以即使导出/新运行发生在读取中间，也不会把旧 quality 与新日表拼在一个响应里。测试 `test_failed_export_rolls_back_marts_and_leaves_previous_run_visible` 模拟暂存导出 IO 失败，断言运行历史仍只有上一版、summary 非空、上一版日活 CSV 字节未变、无残留 `.staging-*`。

## 5. 导出物格式

| 文件 | 格式 |
|---|---|
| `dau_daily.csv` | UTF-8，表头 `date,dau,event_count,events_per_active_user`；12 个自然日均有一行 |
| `rejected_events.csv` | UTF-8，`source_row_no,event_id,user_id,event_type,event_time,channel,reject_reason`；默认全部拒绝行，可用 `--no-rejected-export` 关闭文件导出但数据库保留 |
| `data_quality.json` | 版本、project、run_id、分析窗口/时区、原始/重复/拒绝/有效/用户/日数、有效率/重复率、五类原因计数 |
| `run_summary.json` | status、run_id、UTC 起止、耗时、输入路径与 SHA/字节、参数、Python/DuckDB/platform 环境、quality、输出路径、各表行数 |

所有 JSON `ensure_ascii=False` 且缩进 2 空格；CSV 用 LF 行尾。manifest 的预期质量可与运行结果在测试中逐项比较。

## 6. 独立复核器设计

`verifier.recompute_from_raw(input,start,days)` **不查询 `fact_events` 或 `daily_active_users` 来生成结果**，而是只用标准库逐行重读原始 CSV：

1. 维护 `seen: dict[event_id, fingerprint]`；空 ID 不参与去重。遇到已见 ID，重复行 +1、记入重复 ID 集；若 `hash(规范化内容四元组)` 与首次不同则记冲突 ID。
2. 按与 SQL 一致的优先级和 Python 正则/`datetime.fromisoformat` 重新分类；UTC 时刻 `.astimezone(固定 UTC+8)` 得本地日。
3. 对有效事件维护每天 `set(user_id)` 与事件计数，最后按日期生成独立期望 `daily`；同时生成自己的质量字典（含比率）。
4. 比较 `run_summary.json`、`data_quality.json` 的每个质量字段；逐行比较 `dau_daily.csv` 的日期、DAU、事件数及比率容差（0.011，来自两位小数舍入差异）。
5. 输入文件 SHA-256 与 summary 对照；若提供数据库（默认执行），只读查询 raw/fact/rejected 行数及 `daily_active_users`，与 Python 重算值比较。
6. 返回 `passed/failed`、各项 check 状态、差异列表、独立计算质量；CLI 写 `verification_report.json`，失败退出码 1。

测试 `test_tampered_export_is_detected` 修改导出 CSV 的一条 DAU，验证器必须报告 CSV 差异但数据库仍与独立重算一致；证明复核确实在检查输出，而不是恒返回通过。

## 7. 服务层与 HTTP 接口

`get_dashboard_payload(db)` 只读打开 DuckDB；若库不存在、无已完成运行或日表为空抛 `WarehouseNotReady`。返回：

```json
{
  "meta": {"project":"…","version":"1.0.0","run_id":"…","finished_at_utc":"…","duration_ms":2347.3,"analysis_start":"2026-10-12","analysis_end":"2026-10-23","timezone":"Asia/Shanghai","raw_rows":1074000,"valid_events":1000000,"valid_users":8000,"active_days":12,"source_sha256":"…","python":"3.14.6","duckdb":"2.0.1"},
  "quality": {"raw_rows":"…","reject_reason_counts":{}},
  "daily": [{"date":"2026-10-12","dau":7848,"event_count":76450,"events_per_active_user":9.74}],
  "daily_event_types": [{"date":"…","event_type":"view","event_count":0,"active_users":0}],
  "daily_channels": [{"date":"…","channel":"app","event_count":0,"active_users":0}],
  "daily_hourly": [{"date":"…","hour":0,"event_count":0}]
}
```

接口：

| 方法与路径 | 正常响应 | 异常 |
|---|---|---|
| `GET /` `/index.html` | 200 HTML | 资产缺失时 404 JSON |
| `GET /static/styles.css` `/static/app.js` `/static/favicon.svg` | 200 对应 MIME | 仅固定白名单，其余路径 404；不接受路径参数，杜绝任意文件读取 |
| `GET /api/health` | 200 `{"status":"ok","service":"uba-dashboard","version":"1.0.0","run_id":"…","days":30}` | 未就绪 503 `not_ready`；其他内部异常 500 |
| `GET /api/dashboard` | 200 上述 JSON，`ensure_ascii=False, allow_nan=False` | 未就绪 503；其他内部异常 500 |
| 其他 | 404 `{"error":"not_found"}` | — |

`ThreadingHTTPServer` 守护线程，`allow_reuse_address`；默认绑定 `127.0.0.1:8000`。响应头含 `X-Content-Type-Options:nosniff`、`Referrer-Policy:no-referrer`、CSP `default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; base-uri 'none'`。页面不加载外网资源；API `Cache-Control:no-store`。`--verbose` 可选日志，默认安静，避免测试/正常使用时噪声。

## 8. 前端详细设计

### 8.1 布局与视觉

- 固定深蓝侧栏（品牌“流析 USER PULSE”、四个锚点导航、本地离线状态），主区域为浅色数据驾驶舱；1600 px 截图使用四列 KPI + 12 栅格图表，≤1320 px KPI 两列，≤1150 px 侧栏收窄/图表重排，≤820 px 隐藏侧栏单列，≤480 px 单列卡片。提交前按用户要求移除侧栏底部的版本/技术栈文字与主区域底部运行状态条，运行版本、耗时等仍保留在 API 元数据、日志和导出物中。
- 顶部刷新按钮、导出当前区间按钮；加载/错误状态面板与重试。
- 颜色：蓝主色表示 DAU/事件，琥珀突出峰值与重复，紫/青/橙等区分事件类型与质量段，不仅靠颜色也提供文字标签/数值。

### 8.2 数据加载与筛选

1. `loadData()` 请求 `/api/dashboard`，校验 `daily` 非空，保存 `payload/minDate/maxDate`，默认区间为全部日期。
2. 预设按钮 `data-window=7/14/0`：7/14 取 `maxDate-(n-1)` 至 `maxDate`；0 为全部；数据天数不足时按钮禁用。自定义日期 input 有 min/max，以**字典序 ISO 字符串比较**校验并约束（不能把数值 `Math.max/min` 用在日期字符串，这曾是实际缺陷）。
3. `buildView()` 对 `daily` 按日期过滤；事件类型/渠道/小时只累加所选区间的 `event_count`。**随区间变化**的 KPI：日均 DAU = 日 DAU 算术平均四舍五入；峰值 = 最大 DAU 最早出现日；有效事件总量 = 区间 event_count 和；事件/活跃用户日 = 区间事件和 ÷ 区间 DAU 和。KPI 均值趋势为后一半日数均值相对前一半的变化，奇数天舍去中间日，天数不足 4 显示“区间较短”。**全量口径**：数据质量只有按整次运行统计的原始/重复/拒绝维度，因此健康卡片标题明确为“全量数据有效率”，脚注写“全量口径 · 不随日期筛选”；质量区标题说明“以下为最近一次完整运行的全量口径，不随上方日期筛选变化”，徽标显示“全量 12 天 · 有效率 93.11%”。切换近7日时该卡片保持全量 93.11%，不会伪装成近7日有效率。
4. 日期标题、区间摘要、时区标签等用 `textContent` 设置，不使用不可信数据拼 HTML。图表 tooltip 只用数值与固定中文标签。页面底部不展示内部运行版本、组件版本、run_id、耗时或输入哈希；这些审计信息仍在 `/api/dashboard` 的 `meta`、运行摘要和日志中，便于追溯但不占用驾驶舱视觉。

### 8.3 图表

- **DAU 趋势**：原生 SVG 面积图 + 平滑三次贝塞尔折线；横向四条网格线；y 轴 `niceCeil` 取整；横轴至多约 6 个刻度并保留首尾；虚线为区间平均 DAU；蓝色小圆点标每个日期；峰值外圈浅琥珀/内圈白芯突出；透明覆盖层监听 `pointermove` 动态算最近日期索引，显示竖向虚线、焦点圆与固定定位 tooltip（日期、星期、DAU、有效事件、人均事件）。窗口宽度变化经 130 ms debounce 重绘。
- **事件类型构成**：环形图，6 个已知类型固定色与顺序；圆环 `stroke-dasharray` 留 2.1 px 间隔；中心显示总有效事件紧凑值（如 1.00M），下方两列图例显示中文名、英文代码、占比、事件量；同时提供 `<title>`。
- **活跃时段**：24 根柱，按所选日期事件量汇总；普通柱蓝色纵向渐变，峰值柱琥珀渐变；tooltip 显示小时区间、事件量、占区间比例；底部显示高峰占比、18–22 时/00–05 时合计，文字直接用真实值计算。
- **渠道贡献**：三行（App/Web/小程序，未知渠道有数据时才显示），每行名称、代码、占比、数量、按最大值归一化宽度的进度条；文末明确“按事件量计算，不代表去重用户占比”。
- **质量区（全量运行口径，独立于日期筛选）**：标题、徽标、卡片名和 KPI 脚注都明确说明全量；流向条宽度=有效/重复/拒绝占原始比例（三段合计 100%）；三组数量；四步处理链（原始行数→去重后待检→有效条数→天数·人数）；四个事实卡；拒绝原因五条横向条按最大拒绝数归一化，显示数量及占拒绝的百分比，颜色固定并在 label 写明英文代码；底部自动生成行数守恒等式与重复/冲突 ID 数。真实浏览器脚本额外断言这些“全量”标签在默认和近7日筛选下都可见且健康度保持全量值。
- 所有动画/过渡尊重 `prefers-reduced-motion`；键盘焦点有清晰 outline；按钮为真实 `<button type>`，日期有 label/aria-label，图表容器有 role img 与 aria-label，另有可展开的逐日 data table 作为可访问、可核对的表格替代。

### 8.4 导出与页面证据

`exportCurrentRange()` 只导出当前过滤后 `state.view.daily`，表头 `date,dau,event_count,events_per_active_user`，前置 UTF-8 BOM、CRLF，文件名 `dau_<start>_<end>.csv`，通过 Blob + 临时 `<a download>` 触发；1.2 秒后释放 URL，按钮短暂显示“已导出 N 天”。真浏览器测试验证 2026-10-14～10-20 下载 7 行并与 API payload 完全一致。

## 9. 失败处理与日志

| 场景 | 处理 |
|---|---|
| 参数非法（事件数 0、比例越界、日期格式错） | `GeneratorError/PipelineError`，CLI stderr 输出中文原因，返回 1 |
| 缺文件/缺列/仅表头/清洗后 0 有效事件 | 明确 `PipelineError/InputFormatError`；事务回滚 |
| DuckDB 异常/IO 错误 | CLI 捕获，返回 1，不打印成功摘要 |
| 仓库未就绪 | `serve` 启动前返回 1 提示先 `demo`；直接访问 API 时 503 JSON |
| 前端 fetch 失败/HTTP 非 2xx | 隐藏加载层，显示错误面板与服务器 detail，可点重试 |
| 图表无数据/拒绝为 0 | 空状态或 0% 显示，不除零（显示 `0.0%`/DAU 为 0 时比率 0） |
| 控制台日志 | 成功摘要列出运行 ID、每类计数、有效率、耗时、导出路径；verbose 可选HTTP日志；测试默认安静 |

## 10. 依赖、可移植与代码来源

- 运行时：`requirements.txt` 仅固定 `duckdb==2.0.1`；实测 Python 3.14.6、Windows 11。时区换算由 DuckDB SQL 的 ICU 函数完成，不依赖 Python `zoneinfo` 的额外 `tzdata` 包；已在只装 DuckDB 的干净虚拟环境中复跑测试通过，最终功能修复后又在项目环境复跑 24 项全部通过。`tests` 只依赖标准库 `unittest` 与 DuckDB。
- 可选证据工具：`requirements-dev.txt` 固定 `playwright==1.66.1`；`scripts/ui_smoke.py` 需要可用的 Chromium，可 `python -m playwright install chromium` 或 `--executable` 指定已有程序。它不属于业务运行时。
- Git 作者暂用本地中性身份 `uba-student <uba-student@localhost>`，仅用于本次离线提交，不声称真实个人姓名；最终提交前可改为本人配置。
- 项目业务代码、文档、测试均为本次实训对话中新编写；没有复制外部业务代码片段。使用 DuckDB、Playwright、Chromium、Python 标准库遵循各自开源许可，未修改其源码。数据完全合成。
