#!/usr/bin/env python3
"""Optional real-browser smoke test using Playwright.

Prerequisites:
    pip install -r dependencies/requirements-dev.txt
    python -m playwright install chromium        # or set UBA_CHROMIUM_EXECUTABLE
    python code/app.py serve                     # keep the dashboard running

Example:
    python code/scripts/ui_smoke.py --base-url http://127.0.0.1:8000
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import sys
import urllib.request
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]


def _round_half_up(value: float) -> int:
    return int(math.floor(value + 0.5))


def main() -> int:
    parser = argparse.ArgumentParser(description="Run real-browser checks and save evidence screenshots")
    parser.add_argument("--base-url", default=os.environ.get("UBA_DASHBOARD_URL", "http://127.0.0.1:8000"))
    parser.add_argument("--screenshots-dir", default=str(ROOT / "docs" / "evidence" / "screenshots"))
    parser.add_argument("--report", default=str(ROOT / "docs" / "evidence" / "ui_smoke_report.json"))
    parser.add_argument("--executable", default=os.environ.get("UBA_CHROMIUM_EXECUTABLE"))
    parser.add_argument("--custom-start", default="2026-10-14", help="自定义筛选起始日，须在演示数据窗口内")
    parser.add_argument("--custom-end", default="2026-10-20", help="自定义筛选结束日，须在演示数据窗口内")
    args = parser.parse_args()
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        print("[ERROR] 请先执行 pip install -r dependencies/requirements-dev.txt", file=sys.stderr)
        raise SystemExit(2) from exc

    base = args.base_url.rstrip("/")
    artifacts = Path(args.screenshots_dir)
    artifacts.mkdir(parents=True, exist_ok=True)
    report_path = Path(args.report)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(base + "/api/dashboard", timeout=10) as response:
        payload: dict[str, Any] = json.loads(response.read())
    daily = payload["daily"]

    report: dict[str, Any] = {"status": "failed", "base_url": base, "checks": {}, "screenshots": [], "console_errors": [], "page_errors": []}
    launch_args: dict[str, Any] = {"headless": True, "args": ["--no-sandbox", "--disable-gpu"]}
    if args.executable:
        launch_args["executable_path"] = args.executable
    with sync_playwright() as pw:
        browser = pw.chromium.launch(**launch_args)
        context = browser.new_context(
            viewport={"width": 1600, "height": 1100},
            device_scale_factor=1,
            locale="zh-CN",
            accept_downloads=True,
        )
        page = context.new_page()
        page.on("console", lambda msg: report["console_errors"].append(msg.text) if msg.type == "error" else None)
        page.on("pageerror", lambda error: report["page_errors"].append(str(error)))
        response = page.goto(base + "/", wait_until="networkidle")
        assert response is not None and response.status == 200
        page.wait_for_selector("#dashboardContent:not([hidden])", timeout=15000)
        page.wait_for_function("document.querySelectorAll('#dauChart svg').length === 1", timeout=10000)
        page.wait_for_timeout(400)
        report["checks"]["page_loaded"] = page.title().startswith("流析 · 用户行为分析驾驶舱")
        report["checks"]["title"] = page.title()
        report["checks"]["initial_range"] = page.locator("#rangeSummary").inner_text()
        total = len(daily)
        events_total = sum(row["event_count"] for row in daily)
        avg_total = _round_half_up(sum(row["dau"] for row in daily) / total)
        report["checks"]["initial_kpis_match"] = (
            page.locator("#kpiAvgDau").inner_text() == f"{avg_total:,}"
            and page.locator("#kpiEvents").inner_text() == f"{events_total:,}"
            and page.locator("#kpiHealth").inner_text() == f"{payload['quality']['valid_rate_percent']:.2f}%"
        )
        health_label = page.locator(".kpi-card.kpi-teal .kpi-label").inner_text()
        health_foot = page.locator(".kpi-card.kpi-teal .kpi-foot").inner_text()
        quality_badge = page.locator("#qualityBadge").inner_text()
        report["checks"]["quality_scope_labelled_global"] = (
            "全量" in health_label
            and "不随日期筛选" in health_foot
            and quality_badge.startswith("全量")
            and "不随上方日期筛选变化" in page.locator("#quality .section-heading p:not(.eyebrow)").inner_text()
        )
        report["checks"]["initial_nav_is_overview"] = page.locator(".nav-item.is-active").inner_text() == "运营总览"
        report["checks"]["footer_metadata_removed"] = (
            page.locator(".sidebar-foot, .footer, #footerRun, #footerMeta, #navVersion").count() == 0
        )
        report["checks"]["chart_counts"] = {
            "dau_svg": page.locator("#dauChart svg").count(),
            "daily_table_rows": page.locator("#dailyTable tbody tr").count(),
            "type_legend_items": page.locator("#typeLegend .legend-item").count(),
            "hourly_bars": page.locator("#hourlyChart svg rect").count(),
            "channel_rows": page.locator("#channelBars .channel-item").count(),
            "reason_rows": page.locator("#reasonBars .reason-item").count(),
        }

        overview = artifacts / "dashboard_overview_1m.png"
        page.screenshot(path=str(overview), full_page=False)
        report["screenshots"].append(str(overview.relative_to(ROOT)))
        full = artifacts / "dashboard_full_1m.png"
        page.screenshot(path=str(full), full_page=True)
        report["screenshots"].append(str(full.relative_to(ROOT)))

        # Hover interaction on the transparent overlay of the DAU SVG.
        overlay = page.locator("#dauChart svg rect[fill='transparent']")
        box = overlay.bounding_box()
        assert box is not None
        page.mouse.move(box["x"] + box["width"] * 0.52, box["y"] + box["height"] * 0.5)
        page.wait_for_timeout(200)
        tooltip = page.locator("#chartTooltip")
        report["checks"]["tooltip_visible"] = tooltip.is_visible()
        tooltip_text = tooltip.inner_text() if tooltip.is_visible() else ""
        report["checks"]["tooltip_contains_dau"] = "日活跃用户" in tooltip_text and "有效事件数" in tooltip_text
        report["checks"]["tooltip_sample"] = tooltip_text.replace("\n", " | ")
        page.mouse.move(10, 10)
        page.wait_for_timeout(100)

        # Preset interaction: last 7 days.
        page.locator(".preset-btn[data-window='7']").click()
        page.wait_for_timeout(250)
        last7 = daily[-7:]
        avg7 = _round_half_up(sum(row["dau"] for row in last7) / len(last7))
        events7 = sum(row["event_count"] for row in last7)
        report["checks"]["last7_range"] = page.locator("#rangeSummary").inner_text()
        report["checks"]["last7_active_button"] = page.locator(".preset-btn.is-active").inner_text()
        report["checks"]["last7_dom"] = {
            "avg": page.locator("#kpiAvgDau").inner_text(),
            "events": page.locator("#kpiEvents").inner_text(),
            "table_rows": page.locator("#dailyTable tbody tr").count(),
        }
        report["checks"]["last7_kpis_match"] = (
            report["checks"]["last7_dom"]["avg"] == f"{avg7:,}"
            and report["checks"]["last7_dom"]["events"] == f"{events7:,}"
            and report["checks"]["last7_dom"]["table_rows"] == 7
        )
        report["checks"]["last7_global_quality_stays_full_and_labelled"] = (
            page.locator("#kpiHealth").inner_text() == f"{payload['quality']['valid_rate_percent']:.2f}%"
            and "全量" in page.locator(".kpi-card.kpi-teal .kpi-label").inner_text()
            and "全量" in page.locator("#qualityBadge").inner_text()
        )
        last7_shot = artifacts / "dashboard_last7_1m.png"
        page.screenshot(path=str(last7_shot), full_page=False)
        report["screenshots"].append(str(last7_shot.relative_to(ROOT)))

        # Custom inclusive interval and browser-generated CSV download.
        page.locator("#startDate").fill(args.custom_start)
        page.locator("#startDate").dispatch_event("change")
        page.locator("#endDate").fill(args.custom_end)
        page.locator("#endDate").dispatch_event("change")
        page.wait_for_timeout(250)
        report["checks"]["custom_range"] = page.locator("#rangeSummary").inner_text()
        expected_custom = [row for row in daily if args.custom_start <= row["date"] <= args.custom_end]
        with page.expect_download(timeout=10000) as download_info:
            page.locator("#exportBtn").click()
        download = download_info.value
        saved = artifacts / f"exported_dau_{args.custom_start}_to_{args.custom_end}.csv"
        download.save_as(str(saved))
        with saved.open("r", encoding="utf-8-sig", newline="") as handle:
            exported_rows = list(csv.DictReader(handle))
        report["checks"]["download_name"] = download.suggested_filename
        report["checks"]["download_rows"] = len(exported_rows)
        report["checks"]["download_matches_dashboard_payload"] = (
            len(exported_rows) == len(expected_custom)
            and all(
                row["date"] == expected["date"]
                and int(row["dau"]) == expected["dau"]
                and int(row["event_count"]) == expected["event_count"]
                for row, expected in zip(exported_rows, expected_custom)
            )
        )

        # Return to full range, then capture the data-quality area.
        page.locator(".preset-btn[data-window='0']").click()
        page.wait_for_timeout(250)
        page.locator(".nav-item[data-nav='quality']").click()
        page.wait_for_timeout(500)
        report["checks"]["quality_nav_active"] = page.locator(".nav-item.is-active").inner_text() == "数据质量"
        quality_shot = artifacts / "dashboard_quality_1m.png"
        page.screenshot(path=str(quality_shot), full_page=False)
        report["screenshots"].append(str(quality_shot.relative_to(ROOT)))
        report["checks"]["final_range"] = page.locator("#rangeSummary").inner_text()
        report["checks"]["console_error_count"] = len(report["console_errors"])
        report["checks"]["page_error_count"] = len(report["page_errors"])
        context.close()
        browser.close()

    boolean_checks = [
        value for key, value in report["checks"].items()
        if isinstance(value, bool)
    ]
    report["status"] = "passed" if all(boolean_checks) and not report["console_errors"] and not report["page_errors"] else "failed"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
