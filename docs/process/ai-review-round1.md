# 独立设计评审原始回复（第 1 轮）

> 记录说明：这是主智能体在编写业务代码前，通过独立 `design-reviewer` 子智能体进行的只读评审。子智能体只收到需求文档和角色/输出约束，不共享主实现过程；以下为工具实际回传的回复正文，保留原文。它是 AI 辅助评审，不是人类专家意见，也不是性能/测试结论。

已只读审阅docs/00-requirements.md（v1.0），未改文件、未运行测试。

一、5个风险  
①去重键：FR-05“规范化event_id”与§5“保留原值”须统一trim/大小写与冲突判据；先去重后校验，首条非法仍占ID，后续合法同ID只算重复。  
②时区：仅收带时区时间，严格解析转UTC，再按固定+8归日判窗；窗口为上海自然日半开[09-01,10-01)，勿按UTC截日。  
③清洗：“系统/测试账号不纳入”缺识别规则与拒绝原因；空/未知渠道应归unknown且仍有效，拒绝优先级须定。  
④计数：删重按行、重复/冲突ID按ID；幂等仅限事实/聚合，不含run_id、历史、时间摘要；同输入日活表应确定。  
⑤指标：DAU=按上海日对有效事件user_id去重，不能加总维度；驾驶舱、区间CSV同口径，明确闭区间、零活跃日、质量范围。

二、6个验收场景  
①同种子生成两次：CSV字节/哈希一致，行数=raw_rows。  
②同用户同上海日3个不同event_id：DAU=1、event_count=3；跨两日各1。  
③09-01T16:30Z只归09-02；08-31T16:00Z入窗、09-30T16:00Z出窗。  
④精确重复：原始行−1、删重行+1、有效数不增；同ID异内容留首行、冲突ID=1；首条非法、次条同ID合法时均无效。  
⑤五类非法各一：原因正确、只记一次、不入事实；含缺时区、非法日期、多缺陷叠加按优先级。  
⑥完整运行：原始行=删重行+拒绝行+有效行，表、三导出齐全；/、/api/health、/api/dashboard均200，筛选KPI与区间CSV等于直查DuckDB。

三、3条建议  
①DuckDB唯一事实源，分层原始→去重→拒绝→事实→聚合；稳定行号+ROW_NUMBER()按event_id取首条，用集合SQL，不逐行Python/手拼SQL。  
②时间入口严格解析一次，存UTC与local_date；run、Web共用查询聚合，按local_date筛；标准库HTTP只读参数化、默认127.0.0.1。  
③幂等键=输入哈希+版本+参数，事务重建事实/聚合，run_id、历史仅审计；百万级用DuckDB批量入仓并实测，不编造耗时/吞吐数字。

四、范围  
必须：FR-01~10、NFR-01~06、AC-01~10。  
可选：图表美化、历史浏览、额外导出。  
不纳入：真实埋点、Hadoop/Spark/Flink、实时流、鉴权、多租户、画像、留存/漏斗/归因；也不扩为微服务、容器编排、云服务。

## 主智能体的处置摘要

| 建议/风险 | 处置 | 实际落点 |
|---|---|---|
| `event_id` 保留原值与去重规范化矛盾 | 接受，修正需求：去首尾空白后作为幂等键，其余保留 | `docs/00-requirements.md`；`test_cleaning_normalisation_rejection_priority_and_audit_table` |
| 首条非法仍占 ID，后续合法同 ID 仍是重复 | 接受，rank 先于分类；`event_id IS NULL` 时 rank=1 单独处理 | `test_duplicate_event_id_keeps_first_row_and_reports_conflicts` |
| 时区半开窗口与边界 | 接受，固定 UTC+8 本地日期；验证 16:00Z 边界、08-31T16:00Z 入窗、09-02T16:00Z 出窗和无时区拒绝 | `test_timezone_boundaries_are_shanghai_local_days_and_facts_store_utc` |
| 系统/测试账号缺识别规则 | 接受，按 `^U[0-9]{6}$`，异常如 robot_01/SYS0001 归 `invalid_user_id` | 需求数据字典、清洗优先级测试 |
| 未知渠道仍有效 | 接受，归 `unknown` 而不拒绝 | 同上测试：kiosk/空值→unknown |
| 幂等仅限业务结果 | 接受并限定：事实/日活导出确定，run_id/时间/历史变化 | `test_rerun_keeps_history_but_business_result_is_idempotent` |
| DAU 不可对维度求和 | 接受，后端各自聚合；前端渠道图只算事件量，质量说明口径 | 服务层测试、前端说明、文档 |
| DuckDB 集合 SQL + 稳定行号取首条 | 接受并实现 | `pipeline.py` 的 `_row_no` + `ROW_NUMBER` |
| 严格解析一次、共享聚合、标准库只读 service | 接受，服务直接读 DuckDB 日表，不在前端重造指标 | `service.py`、`server.py` |
| 输入哈希+版本+参数作为幂等键 | **部分接受**：记录输入 SHA、版本、参数并保证业务表确定性；未实现“相同键跳过运行/缓存命中”，因为本地全量重跑只需秒级，增加缓存失效复杂度不划算 | `pipeline_runs`、summary；测试只声明事实/导出幂等，不宣称跳过执行 |
| 百万级实测，不编造数字 | 接受，实际跑三档规模并保留原始日志/JSON；旧版慢数据也保留 | `docs/evidence/benchmark_results.json`、`controlled-retest.md` |

评审的价值在于提前统一了口径并补充边界测试；其建议不是命令，未验证处未包装成结论。同模型不同上下文的独立评审仍可能有共同盲点，因此另有实际运行、独立 verifier 和真实浏览器复测。
