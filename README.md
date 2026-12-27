# 基于大数据的用户行为分析系统

大数据综合实训第 03 题。这个项目用 Python 和 DuckDB 在本地完成用户行为分析：先生成模拟的用户行为日志，再经过清洗、去重和按日统计，得到每天有多少活跃用户（DAU），最后用网页展示结果。

项目只使用程序合成的数据，不包含真实用户信息。

![驾驶舱总览](docs/evidence/screenshots/dashboard_overview_1m.png)

## 主要功能

- 生成可复现的合成日志，可以设置事件数、人数、天数和异常比例。
- 用 DuckDB 做数据清洗、按 `event_id` 去重、拒绝异常记录和按日聚合。
- 按 Asia/Shanghai 自然日统计 DAU：同一用户一天内的多个事件只算一个活跃用户，跨天分别统计。
- 提供本地驾驶舱，可以查看 DAU 趋势、事件类型、活跃时段、渠道和数据质量，支持日期筛选和 CSV 导出。
- 另外用纯 Python 程序独立重算并核对结果，并编写单元测试和浏览器测试。

## 运行环境

- Windows，PowerShell
- Python 3.12 及以上（实测 Python 3.14.6）
- 第三方依赖见 `requirements.txt`，运行只需要 DuckDB 2.0.1

## 运行方法

在项目根目录执行：

```powershell
cd D:\实训\user-behavior-analytics

# 创建虚拟环境并安装依赖
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 生成数据并运行完整流程
.\.venv\Scripts\python.exe app.py demo

# 启动驾驶舱，浏览器打开 http://127.0.0.1:8000/
.\.venv\Scripts\python.exe app.py serve
```

另开一个终端，可以运行独立复核和测试：

```powershell
cd D:\实训\user-behavior-analytics

# 独立重算并核对结果（需要先运行过 demo）
.\.venv\Scripts\python.exe app.py verify

# 运行 24 项自动化测试
.\.venv\Scripts\python.exe app.py test
```

`serve` 运行时按 `Ctrl+C` 停止。如果 8000 端口已被占用，可以用 `--port 8001` 换一个端口。

如果 `python -m venv` 创建失败，可以使用 uv：

```powershell
uv venv .venv --python D:\python\python.exe
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
```

## 运行结果

最终演示的数据窗口是 2026-10-12 至 2026-10-23，共 12 天。

| 指标 | 结果 |
|---|---:|
| 原始记录 | 1,074,000 |
| 删除重复 | 40,000 |
| 规则拒绝 | 34,000 |
| 有效事件 | 1,000,000 |
| 有效用户 | 8,000 |
| 日均 DAU | 7,856 |
| 峰值 DAU | 7,889（2026-10-18） |
| 数据有效率 | 93.11% |

独立复核、24 项自动化测试和真实浏览器交互测试均已通过。详细的测试数据、耗时和过程记录放在 `docs` 目录中。

## 项目结构

```text
user-behavior-analytics/
├─ app.py                 命令行入口
├─ requirements.txt       运行依赖
├─ src/uba/               Python 源代码
│  ├─ generator.py        生成合成日志
│  ├─ pipeline.py         DuckDB 清洗、去重、统计
│  ├─ verifier.py         独立复核
│  ├─ service.py          查询数据
│  ├─ server.py           本地 HTTP 服务
│  ├─ cli.py              命令行功能
│  └─ web/                驾驶舱页面
├─ tests/                 自动化测试
├─ scripts/               性能测试与浏览器测试脚本
├─ data/sample/           可分享的小样例
├─ examples/sample_run/   小样例的运行结果
└─ docs/                  设计文档、测试记录、进度与 AI 记录
```

`data/demo`、`data/warehouse` 和 `data/output` 是运行时生成的数据，不需要提交，执行 `app.py demo` 会重新生成。

## 文档

- [需求规格说明书](docs/00-requirements.md)
- [总体设计](docs/01-overall-design.md)
- [详细设计](docs/02-detailed-design.md)
- [测试与实测报告](docs/evidence/test-report.md)
- [项目进度](docs/process/progress.md)
- [AI协作记录](docs/process/ai-collaboration.md)
- [受控复测记录](docs/process/controlled-retest.md)
