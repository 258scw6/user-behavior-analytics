# 实现后独立复核原始要点（第 2 轮）

> 记录说明：主智能体完成第一版实现、测试和实测后，继续通过同一独立 `design-reviewer` 子智能体做只读复审。其工具权限为只读检查；发现问题后主智能体修改并由主智能体运行测试/证据重跑。以下是子智能体实际回传的审查要点与最终结论，按时间顺序摘录，不改写为“审查者已经修好”。
>
> 历史条件：本轮的日期、run_id、耗时和“30天”字样是当时9月演示窗口的真实记录，作为过程原文保留；原文中的 `requirements.txt`、`app.py`、`tests/` 等是之后整理目录结构前的路径。最终数据已改为2026-10-12～10-23的12天窗口，缺陷修复与验证方法不变，最终数字以 `docs/evidence/` 中的[原始测试输出](../evidence/test-output.txt)与[浏览器交互测试](../evidence/ui_smoke_report.json)为准。

## 第 2 轮发现（逐条回传）

1. **必填缺失口径不一致（真实缺陷）**：`pipeline.py` 当时仅把 `event_id/user_id` 为空判 `missing_required`；`event_type` 为空会落入 `invalid_event_type`，`event_time` 为空会落入 `invalid_timestamp`，违反“必填缺失优先 missing_required”。`verifier.py` 复制了同一条件，当时测试又只缺 `event_id/user_id`，所以 23 项测试无法发现。
2. **发布/读取一致性风险**：`pipeline.py` 已先 COMMIT，之后才回写 summary 和写导出文件；`service.py` 多次 SELECT 没有显式只读快照事务，会存在旧 quality 配新日表或故障后持久错配的窗口。
3. **全量质量口径标签**：`app.js` 选近7日后“数据有效占比”/质量面板仍为全量，但页面/设计文档没有清楚写“全量”。
4. **依赖清单与 NFR 冲突**：`requirements.txt` 列 `tzdata==2025.3`，而 NFR-04 写仅一项第三方依赖 DuckDB；代码未直接引用 zoneinfo。
5. **行号顺序契约**：`pipeline.py` 以 `ROW_NUMBER() OVER ()` 当源行号/首条顺序，需确认并强化保证，而不是依赖无 ORDER BY 的偶然顺序。

## 主智能体修复后，复审者的中间确认

> “已看到 missing_required、依赖、quality 标签、ORDINALITY、DB提交/读快照修复，方向均正确。……请把最终测试日志落到证据目录，并视时间重跑UI/基准；否则最终证据不能声称对应最终代码。”

补记：主智能体随后新增了导出 IO 故障回滚测试（总数24）、重跑真实浏览器和最终基准/演示并更新了证据时间。

## 最终结论（工具回传原文）

> **最终结论（截至 09:08）**：此前指出的口径、快照一致性、质量面板全量标识、依赖与行号问题均已修复；最新自动日志显示 **24 项测试通过**。本轮复核未发现新的会阻塞 v1.0.0 的代码缺陷；提交后逐个 `os.replace` 的极端故障窗口属于低风险，不构成发布阻塞。
>
> **唯一尚未闭环的发布门槛是证据同步**：目前 `docs/evidence/test-output.txt`、`test-report.md` 与 `README.md:18` 仍是 23 项旧版，`ui_smoke_report.json` 和 demo 复核产物也早于终版代码；基准结果已刷新。待最终 demo/verify、24 项测试日志及 UI 重跑结果保存，并确认与终版一致后，**建议正式发布 v1.0.0**；落盘前暂缓。

## 证据同步结果（主智能体后处理）

| 复审指出的问题/门槛 | 主智能体实际处理与最终证据 |
|---|---|
| `event_type/event_time` 空值优先级 | `pipeline.py` 与 `verifier.py` 改判四个必填字段任一缺失→`missing_required`；`test_pipeline` 扩为14行含空类型/空时间并验证优先级；`test_verifier` 扩为11行独立重算一致；最终 `unittest` 24项全过，日志见[最终测试输出](../evidence/test-output.txt) |
| 提交与 summary/导出不一致窗口 | 事务内先把四类产物写隐藏 staging，summary 回填 `pipeline_runs`，一次 COMMIT 后 `os.replace` 发布；只读 service 显式快照事务；新增模拟暂存导出IO失败→整事务回滚且旧产物/历史不变的测试；最终设计文档与测试报告如实记极端跨文件窗口 |
| 全量质量标签不明确 | KPI 改“全量数据有效率”，脚注“全量口径 · 不随日期筛选”；质量区说明“最近一次完整运行的全量口径…”；徽标“全量30天·有效率…”。真实浏览器脚本新增 `quality_scope_labelled_global`、`last7_global_quality_stays_full_and_labelled` 均为 true；最终截图已刷新 |
| 额外 `tzdata` 与 NFR冲突 | requirements 删除 `tzdata`，项目venv卸载；在仅装 `duckdb==2.0.1`、无 tzdata 的独立干净 venv 复跑当时23项全过，随后最终代码在项目环境24项全过；README/设计文档改为仅DuckDB一项依赖 |
| 源行号顺序契约 | raw_events 改用 `read_csv(...,parallel=false) WITH ORDINALITY` 原生位置列；测试断言E1/E2首条/E3的 `source_row_no` 精确为1/3/5，文件顺序 winner 与行号对齐 |
| 证据早于终版代码 | 最终代码冻结后依次实际重跑：benchmark（09:07）→ 默认百万 demo+verify（09:08，run `20261226T010758Z-ccd51ea3`）→ 浏览器UI（09:09，passed，含新增标签/导航检查）→ `app.py test`（09:10，24项，2.591s，OK）；README、设计、测试报告、AI文档均同步为最终数字与 run id |

这一轮说明独立评审不仅是文字“点头”：它抓到了测试自身遗漏的真实口径 bug 和发布一致性风险，主智能体用代码+回归测试+重跑证据逐项闭环。结论仍只针对 v1.0.0 当前范围，不覆盖未做的真实生产流量、跨浏览器或断电注入。
