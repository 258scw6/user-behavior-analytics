# 基于大数据的用户行为分析系统

这个项目用 Python 和 DuckDB 在本地完成用户行为分析：先生成模拟的用户行为日志，再经过清洗、去重和按日统计，得到每天有多少活跃用户，最后用网页展示结果。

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
- 第三方依赖见 `dependencies/requirements.txt`，运行只需要 DuckDB 2.0.1

## 运行方法

在项目根目录执行：

```powershell
cd D:\实训\user-behavior-analytics

# 创建虚拟环境并安装依赖
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r dependencies\requirements.txt

# 生成数据并运行完整流程
.\.venv\Scripts\python.exe code\app.py demo

# 启动驾驶舱，浏览器打开 http://127.0.0.1:8000/
.\.venv\Scripts\python.exe code\app.py serve
```

另开一个终端，可以运行独立复核和测试：

```powershell
cd D:\实训\user-behavior-analytics

# 独立重算并核对结果（需要先运行过 demo）
.\.venv\Scripts\python.exe code\app.py verify

# 运行 24 项自动化测试
.\.venv\Scripts\python.exe code\app.py test
```

`serve` 运行时按 `Ctrl+C` 停止。如果 8000 端口已被占用，可以用 `--port 8001` 换一个端口。

如果 `python -m venv` 创建失败，可以使用 uv：

```powershell
uv venv .venv --python D:\python\python.exe
uv pip install --python .venv\Scripts\python.exe -r dependencies\requirements.txt
```

## 项目结构

```text
user-behavior-analytics/
├─ code/                  源代码
│  ├─ app.py              命令行入口
│  ├─ src/uba/            主要程序
│  │  ├─ generator.py     生成合成日志
│  │  ├─ pipeline.py      DuckDB 清洗、去重、统计
│  │  ├─ verifier.py      独立复核
│  │  ├─ service.py       查询数据
│  │  ├─ server.py        本地 HTTP 服务
│  │  ├─ cli.py           命令行功能
│  │  └─ web/             驾驶舱页面
│  ├─ tests/              自动化测试
│  └─ scripts/            性能测试与浏览器测试脚本
├─ dependencies/          依赖清单
│  ├─ requirements.txt    运行依赖
│  └─ requirements-dev.txt 可选测试依赖
├─ data/                  数据
│  ├─ sample/             可分享的小样例
│  └─ sample_run/         小样例的运行结果
├─ docs/                  文档
│  ├─ 00-requirements.md  需求规格
│  ├─ 01-overall-design.md 总体设计
│  ├─ 02-detailed-design.md 详细设计
│  ├─ evidence/           测试与实测记录
│  └─ process/            AI协作与复测记录
└─ README.md              项目说明
```

## 文档

- [需求规格说明书](docs/00-requirements.md)
- [总体设计](docs/01-overall-design.md)
- [详细设计](docs/02-detailed-design.md)
- [AI协作记录](docs/process/ai-collaboration.md)
- [受控复测记录](docs/process/controlled-retest.md)
