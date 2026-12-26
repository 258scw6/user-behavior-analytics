/* 流析 · User Pulse — dashboard controller (vanilla JS, no external dependencies). */
(() => {
  "use strict";

  const EVENT_META = {
    view: { label: "浏览", color: "#3977f3" },
    search: { label: "搜索", color: "#18a8c7" },
    click: { label: "点击", color: "#7b5ce6" },
    favorite: { label: "收藏", color: "#f0a11b" },
    share: { label: "分享", color: "#e9659a" },
    submit: { label: "提交", color: "#16ad91" },
  };
  const EVENT_ORDER = ["view", "search", "click", "favorite", "share", "submit"];
  const CHANNEL_META = {
    app: { label: "App 客户端", color: "#3977f3" },
    web: { label: "Web 网页端", color: "#12b5a6" },
    mini_program: { label: "小程序", color: "#f0a11b" },
    unknown: { label: "其他 / 未知", color: "#96a4b8" },
  };
  const CHANNEL_ORDER = ["app", "web", "mini_program", "unknown"];
  const REASON_META = [
    { key: "missing_required", label: "必填字段缺失", code: "missing_required", color: "#ee8171" },
    { key: "invalid_user_id", label: "用户编号不合法", code: "invalid_user_id", color: "#f2a13c" },
    { key: "invalid_event_type", label: "事件类型不合法", code: "invalid_event_type", color: "#dcb53f" },
    { key: "invalid_timestamp", label: "时间戳不合法", code: "invalid_timestamp", color: "#8f7deb" },
    { key: "out_of_window", label: "超出观察窗口", code: "out_of_window", color: "#3ca7c9" },
  ];
  const SVG_NS = "http://www.w3.org/2000/svg";
  const DAY_MS = 86400000;
  const WEEKDAYS = "日一二三四五六";
  const nfInt = new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 0 });
  const nfOne = new Intl.NumberFormat("zh-CN", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  const nfTwo = new Intl.NumberFormat("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

  const state = {
    payload: null,
    start: null,
    end: null,
    minDate: null,
    maxDate: null,
    view: null,
  };

  const $ = (id) => document.getElementById(id);
  const clamp = (value, lo, hi) => Math.min(hi, Math.max(lo, value));
  const fmtInt = (value) => nfInt.format(Number(value) || 0);

  function fmtCompact(value) {
    const n = Number(value) || 0;
    if (n >= 1e9) return (n / 1e9).toFixed(2) + "B";
    if (n >= 1e6) return (n / 1e6).toFixed(2) + "M";
    if (n >= 1e3) return (n / 1e3).toFixed(1) + "k";
    return String(n);
  }

  function fmtAxis(value) {
    const n = Number(value) || 0;
    if (n >= 1e6) return (n / 1e6).toFixed(n % 1e6 === 0 ? 0 : 1) + "M";
    if (n >= 1e3) return (n / 1e3).toFixed(n % 1e3 === 0 ? 0 : 1) + "k";
    return n.toFixed(Number.isInteger(n) ? 0 : 1);
  }

  function fmtDuration(ms) {
    const value = Number(ms) || 0;
    if (value >= 1000) return (value / 1000).toFixed(3) + " s";
    return value.toFixed(0) + " ms";
  }

  function fmtClock(utcText) {
    if (!utcText) return "—";
    const date = new Date(utcText);
    if (Number.isNaN(date.getTime())) return "—";
    return date.toLocaleString("zh-CN", { hour12: false, timeZone: "Asia/Shanghai" });
  }

  function parseISO(iso) { return new Date(iso + "T00:00:00Z"); }
  function toISO(date) { return date.toISOString().slice(0, 10); }
  function addDays(iso, amount) { return toISO(new Date(parseISO(iso).getTime() + amount * DAY_MS)); }
  function dayCount(start, end) { return Math.round((parseISO(end) - parseISO(start)) / DAY_MS) + 1; }
  function dateCN(iso) { const d = parseISO(iso); return `${d.getUTCMonth() + 1}月${String(d.getUTCDate()).padStart(2, "0")}日`; }
  function dateCNLong(iso) { const d = parseISO(iso); return `${d.getUTCFullYear()}年${d.getUTCMonth() + 1}月${d.getUTCDate()}日`; }
  function dateDot(iso) { return String(iso).replaceAll("-", "."); }
  function dateTick(iso) { return iso.slice(5, 10).replace("-", "."); }
  function weekday(iso) { return "周" + WEEKDAYS[parseISO(iso).getUTCDay()]; }

  function setText(id, text) { const node = $(id); if (node) node.textContent = text; }
  function clearNode(node) { node.replaceChildren(); }

  function svgEl(tag, attrs = {}, text = null) {
    const el = document.createElementNS(SVG_NS, tag);
    Object.entries(attrs).forEach(([key, value]) => {
      if (value !== null && value !== undefined) el.setAttribute(key, String(value));
    });
    if (text !== null) el.textContent = text;
    return el;
  }

  function niceCeil(maxValue, intervals = 4) {
    if (!(maxValue > 0)) return intervals;
    const rough = maxValue / intervals;
    const magnitude = Math.pow(10, Math.floor(Math.log10(rough)));
    const residual = rough / magnitude;
    let step;
    if (residual <= 1) step = 1;
    else if (residual <= 2) step = 2;
    else if (residual <= 2.5) step = 2.5;
    else if (residual <= 5) step = 5;
    else step = 10;
    step *= magnitude;
    return Math.ceil(maxValue / step) * step;
  }

  function debounce(fn, wait) {
    let timer = null;
    return (...args) => {
      window.clearTimeout(timer);
      timer = window.setTimeout(() => fn(...args), wait);
    };
  }

  /* Tooltip ------------------------------------------------------------ */
  const tooltip = $("chartTooltip");

  function hideTooltip() {
    if (tooltip) tooltip.hidden = true;
  }

  function placeTooltip(clientX, clientY) {
    if (!tooltip) return;
    tooltip.hidden = false;
    const pad = 14;
    const box = tooltip.getBoundingClientRect();
    let left = clientX + 16;
    if (left + box.width > window.innerWidth - 8) left = clientX - box.width - 16;
    left = clamp(left, 8, Math.max(8, window.innerWidth - box.width - 8));
    let top = clientY - box.height - 13;
    if (top < 8) top = clientY + 19;
    top = clamp(top, 8, Math.max(8, window.innerHeight - box.height - 8));
    tooltip.style.left = left + "px";
    tooltip.style.top = top + "px";
  }

  /* Data load and range selection -------------------------------------- */
  async function loadData() {
    $("loadingState").hidden = false;
    $("errorState").hidden = true;
    $("dashboardContent").hidden = true;
    $("exportBtn").disabled = true;
    $("refreshBtn").disabled = true;
    hideTooltip();
    try {
      const response = await fetch("/api/dashboard", { cache: "no-store" });
      if (!response.ok) {
        let detail = "HTTP " + response.status;
        try {
          const payload = await response.json();
          if (payload && payload.detail) detail = payload.detail;
        } catch (_) { /* keep HTTP status as detail */ }
        throw new Error(detail);
      }
      const payload = await response.json();
      if (!payload || !Array.isArray(payload.daily) || payload.daily.length === 0) {
        throw new Error("接口未返回有效的日活数据。");
      }
      state.payload = payload;
      state.minDate = payload.daily[0].date;
      state.maxDate = payload.daily[payload.daily.length - 1].date;
      state.start = state.minDate;
      state.end = state.maxDate;
      initialiseRangeControls();
      $("loadingState").hidden = true;
      $("dashboardContent").hidden = false;
      $("exportBtn").disabled = false;
      renderAll();
    } catch (error) {
      $("loadingState").hidden = true;
      $("errorState").hidden = false;
      $("errorMessage").textContent = error && error.message ? error.message : "无法读取驾驶舱数据。";
    } finally {
      $("refreshBtn").disabled = false;
    }
  }

  function initialiseRangeControls() {
    const startInput = $("startDate");
    const endInput = $("endDate");
    for (const input of [startInput, endInput]) {
      input.min = state.minDate;
      input.max = state.maxDate;
    }
    startInput.value = state.start;
    endInput.value = state.end;
    const availableDays = dayCount(state.minDate, state.maxDate);
    document.querySelectorAll(".preset-btn").forEach((button) => {
      const windowDays = Number(button.dataset.window);
      button.disabled = windowDays > availableDays;
    });
    updateActivePreset();
  }

  function updateActivePreset() {
    const count = dayCount(state.start, state.end);
    document.querySelectorAll(".preset-btn").forEach((button) => {
      const windowDays = Number(button.dataset.window);
      let active = false;
      if (windowDays === 0) active = state.start === state.minDate && state.end === state.maxDate;
      else active = state.end === state.maxDate && count === windowDays;
      button.classList.toggle("is-active", active);
    });
  }

  function selectPreset(windowDays) {
    if (!state.payload) return;
    if (windowDays === 0) {
      state.start = state.minDate;
      state.end = state.maxDate;
    } else {
      state.end = state.maxDate;
      state.start = state.minDate;
      const candidate = addDays(state.maxDate, -(windowDays - 1));
      if (candidate > state.start) state.start = candidate;
    }
    $("startDate").value = state.start;
    $("endDate").value = state.end;
    updateActivePreset();
    renderAll();
  }

  function onDateInput(which) {
    if (!state.payload) return;
    let start = $("startDate").value || state.minDate;
    let end = $("endDate").value || state.maxDate;
    if (start < state.minDate) start = state.minDate;
    if (start > state.maxDate) start = state.maxDate;
    if (end < state.minDate) end = state.minDate;
    if (end > state.maxDate) end = state.maxDate;
    if (start > end) {
      if (which === "start") end = start;
      else start = end;
    }
    state.start = start;
    state.end = end;
    $("startDate").value = start;
    $("endDate").value = end;
    updateActivePreset();
    renderAll();
  }

  function buildView() {
    const { payload, start, end } = state;
    const daily = payload.daily.filter((row) => row.date >= start && row.date <= end);
    const eventTypes = Object.fromEntries(EVENT_ORDER.map((key) => [key, 0]));
    payload.daily_event_types.forEach((row) => {
      if (row.date >= start && row.date <= end && Object.hasOwn(eventTypes, row.event_type)) {
        eventTypes[row.event_type] += row.event_count;
      }
    });
    const channels = Object.fromEntries(CHANNEL_ORDER.map((key) => [key, 0]));
    payload.daily_channels.forEach((row) => {
      if (row.date >= start && row.date <= end) {
        channels[row.channel] = (channels[row.channel] || 0) + row.event_count;
      }
    });
    const hours = Array.from({ length: 24 }, () => 0);
    payload.daily_hourly.forEach((row) => {
      if (row.date >= start && row.date <= end && row.hour >= 0 && row.hour < 24) {
        hours[row.hour] += row.event_count;
      }
    });
    return { daily, eventTypes, channels, hours };
  }

  function average(values) {
    return values.length ? values.reduce((sum, value) => sum + value, 0) / values.length : 0;
  }

  function renderAll() {
    if (!state.payload) return;
    hideTooltip();
    state.view = buildView();
    const view = state.view;
    const quality = state.payload.quality;
    const avgDau = average(view.daily.map((row) => row.dau));
    const peak = view.daily.reduce((best, row) => (row.dau > best.dau ? row : best), view.daily[0]);
    const totalEvents = view.daily.reduce((sum, row) => sum + row.event_count, 0);
    const totalUserDays = view.daily.reduce((sum, row) => sum + row.dau, 0);
    renderRange(view);
    renderKpis({ view, quality, avgDau, peak, totalEvents, totalUserDays });
    renderDauChart(view.daily, avgDau, peak);
    renderTrendInsight(view.daily, avgDau, peak);
    renderDailyTable(view.daily);
    renderTypeDonut(view.eventTypes);
    renderHourly(view.hours);
    renderChannels(view.channels);
    renderQuality(quality);
    renderMeta(quality);
  }

  function renderRange(view) {
    const n = view.daily.length;
    setText("rangeSummary", `${dateDot(state.start)} — ${dateDot(state.end)} · ${n} 个自然日`);
  }

  /* KPI cards ----------------------------------------------------------- */
  function renderKpis({ quality, avgDau, peak, totalEvents, totalUserDays }) {
    const n = state.view.daily.length;
    setText("kpiAvgDau", fmtInt(Math.round(avgDau)));
    const trend = $("kpiTrend");
    if (n >= 4) {
      const half = Math.floor(n / 2);
      const first = average(state.view.daily.slice(0, half).map((row) => row.dau));
      const second = average(state.view.daily.slice(n - half).map((row) => row.dau));
      const change = first > 0 ? ((second - first) / first) * 100 : 0;
      trend.classList.remove("down", "neutral");
      if (Math.abs(change) < 0.05) {
        trend.textContent = "持平";
        trend.classList.add("neutral");
      } else {
        trend.textContent = `${change > 0 ? "▲" : "▼"} ${Math.abs(change).toFixed(1)}%`;
        if (change < 0) trend.classList.add("down");
      }
    } else {
      trend.textContent = "区间较短";
      trend.classList.add("neutral");
    }
    setText("kpiPeakDau", fmtInt(peak.dau));
    setText("kpiPeakDate", `${dateCN(peak.date)} · ${weekday(peak.date)}`);
    setText("kpiEvents", fmtInt(totalEvents));
    setText("kpiPerUser", (totalUserDays > 0 ? totalEvents / totalUserDays : 0).toFixed(2));
    setText("kpiHealth", Number(quality.valid_rate_percent).toFixed(2) + "%");
    setText("kpiHealthNote", `${fmtInt(quality.valid_events)} / ${fmtInt(quality.raw_rows)}`);
  }

  /* Smooth SVG paths ---------------------------------------------------- */
  function smoothPath(points, tension = 0.165) {
    if (points.length === 0) return "";
    if (points.length === 1) return `M ${points[0].x} ${points[0].y}`;
    let path = `M ${points[0].x.toFixed(2)} ${points[0].y.toFixed(2)}`;
    for (let i = 0; i < points.length - 1; i += 1) {
      const p0 = i > 0 ? points[i - 1] : points[i];
      const p1 = points[i];
      const p2 = points[i + 1];
      const p3 = i + 2 < points.length ? points[i + 2] : p2;
      const c1x = p1.x + (p2.x - p0.x) * tension;
      const c1y = p1.y + (p2.y - p0.y) * tension;
      const c2x = p2.x - (p3.x - p1.x) * tension;
      const c2y = p2.y - (p3.y - p1.y) * tension;
      path += ` C ${c1x.toFixed(2)} ${c1y.toFixed(2)}, ${c2x.toFixed(2)} ${c2y.toFixed(2)}, ${p2.x.toFixed(2)} ${p2.y.toFixed(2)}`;
    }
    return path;
  }

  /* Daily active users chart ------------------------------------------- */
  function dauTooltipHTML(row) {
    return [
      `<span class="tt-date">${dateCNLong(row.date)} · ${weekday(row.date)}</span>`,
      `<div class="tt-row"><span class="tt-label"><i class="tt-dot"></i>日活跃用户</span><span class="tt-value">${fmtInt(row.dau)}</span></div>`,
      `<div class="tt-row"><span class="tt-label"><i class="tt-dot" style="background:#28b8b7"></i>有效事件数</span><span class="tt-value">${fmtInt(row.event_count)}</span></div>`,
      `<div class="tt-row"><span class="tt-label">人均事件数</span><span class="tt-value">${Number(row.events_per_active_user).toFixed(2)}</span></div>`,
    ].join("");
  }

  function renderDauChart(daily, avgDau, peakRow) {
    const container = $("dauChart");
    clearNode(container);
    if (!daily.length) {
      const empty = document.createElement("div");
      empty.className = "chart-empty";
      empty.textContent = "所选区间暂无数据";
      container.appendChild(empty);
      return;
    }
    const w = Math.max(320, Math.round(container.clientWidth || 720));
    const h = Math.max(230, Math.round(container.clientHeight || 304));
    const margin = { top: 21, right: 19, bottom: 29, left: 49 };
    const plotW = w - margin.left - margin.right;
    const plotH = h - margin.top - margin.bottom;
    const n = daily.length;
    const values = daily.map((row) => row.dau);
    const rawMax = Math.max(...values, avgDau, 1);
    const yMax = niceCeil(rawMax * 1.08, 4);
    const xAt = (index) => margin.left + (n === 1 ? plotW / 2 : (index / (n - 1)) * plotW);
    const yAt = (value) => margin.top + plotH - (value / yMax) * plotH;
    const baseline = margin.top + plotH;
    const points = daily.map((row, index) => ({ x: xAt(index), y: yAt(row.dau) }));
    const svg = svgEl("svg", { viewBox: `0 0 ${w} ${h}`, width: w, height: h, "aria-hidden": "true" });

    const defs = svgEl("defs");
    const areaGradient = svgEl("linearGradient", { id: "dauAreaGradient", x1: 0, y1: 0, x2: 0, y2: 1 });
    areaGradient.append(
      svgEl("stop", { offset: "0%", "stop-color": "#3f7cf5", "stop-opacity": 0.31 }),
      svgEl("stop", { offset: "67%", "stop-color": "#4b91f4", "stop-opacity": 0.085 }),
      svgEl("stop", { offset: "100%", "stop-color": "#60a5fa", "stop-opacity": 0.012 }),
    );
    defs.appendChild(areaGradient);
    svg.appendChild(defs);

    // Horizontal grid + y ticks.
    const intervals = 4;
    for (let i = 0; i <= intervals; i += 1) {
      const value = (yMax / intervals) * i;
      const y = yAt(value);
      svg.appendChild(svgEl("line", {
        x1: margin.left, x2: margin.left + plotW, y1: y, y2: y,
        stroke: i === 0 ? "#dfe6f0" : "#edf1f7", "stroke-width": 1,
      }));
      svg.appendChild(svgEl("text", {
        x: margin.left - 10, y: y + 3.5, "text-anchor": "end",
        fill: "#94a3b8", "font-size": 10,
      }, fmtAxis(value)));
    }

    // X ticks: inclusive first and last dates.
    const tickIndexes = new Set([0, n - 1]);
    const step = Math.max(1, Math.ceil((n - 1) / 5));
    for (let i = 0; i < n; i += step) tickIndexes.add(i);
    Array.from(tickIndexes).sort((a, b) => a - b).forEach((index) => {
      const anchor = index === 0 ? "start" : index === n - 1 ? "end" : "middle";
      let x = xAt(index);
      if (index === 0) x = margin.left;
      if (index === n - 1) x = margin.left + plotW;
      svg.appendChild(svgEl("text", {
        x, y: h - 6, "text-anchor": anchor, fill: "#8fa0b6", "font-size": 10,
      }, dateTick(daily[index].date)));
    });

    const linePath = smoothPath(points);
    const areaPath = `${linePath} L ${points[n - 1].x.toFixed(2)} ${baseline.toFixed(2)} L ${points[0].x.toFixed(2)} ${baseline.toFixed(2)} Z`;
    svg.appendChild(svgEl("path", { d: areaPath, fill: "url(#dauAreaGradient)" }));

    const meanY = yAt(avgDau);
    svg.appendChild(svgEl("line", {
      x1: margin.left, x2: margin.left + plotW, y1: meanY, y2: meanY,
      stroke: "#9facbf", "stroke-width": 1.25, "stroke-dasharray": "5 5", opacity: 0.92,
    }));

    svg.appendChild(svgEl("path", {
      d: linePath, fill: "none", stroke: "#3373f2", "stroke-width": 2.7,
      "stroke-linecap": "round", "stroke-linejoin": "round",
    }));

    if (n <= 45) {
      points.forEach((point) => {
        svg.appendChild(svgEl("circle", {
          cx: point.x, cy: point.y, r: 2.8, fill: "#ffffff", stroke: "#3474ef", "stroke-width": 1.65,
        }));
      });
    }

    const peakIndex = daily.findIndex((row) => row.date === peakRow.date);
    if (peakIndex >= 0) {
      const p = points[peakIndex];
      svg.appendChild(svgEl("circle", { cx: p.x, cy: p.y, r: 9, fill: "rgba(239,158,24,0.18)" }));
      svg.appendChild(svgEl("circle", {
        cx: p.x, cy: p.y, r: 4.6, fill: "#fffaf0", stroke: "#e99616", "stroke-width": 2.4,
      }));
    }

    // Interaction layer.
    const guide = svgEl("line", {
      x1: 0, x2: 0, y1: margin.top, y2: baseline, stroke: "#7f9bd4",
      "stroke-width": 1, "stroke-dasharray": "3 3", opacity: 0,
    });
    const focusDot = svgEl("circle", {
      cx: 0, cy: 0, r: 5.3, fill: "#fff", stroke: "#2863e5", "stroke-width": 2.5, opacity: 0,
    });
    svg.append(guide, focusDot);
    const overlay = svgEl("rect", {
      x: margin.left, y: margin.top, width: plotW, height: plotH, fill: "transparent",
    });
    overlay.setAttribute("style", "cursor: crosshair");
    const onMove = (event) => {
      const bounds = svg.getBoundingClientRect();
      const pointerX = (event.clientX - bounds.left) * (w / bounds.width);
      const ratio = plotW > 0 ? (pointerX - margin.left) / plotW : 0;
      const index = clamp(Math.round(ratio * Math.max(1, n - 1)), 0, n - 1);
      const row = daily[index];
      const point = points[index];
      guide.setAttribute("x1", point.x);
      guide.setAttribute("x2", point.x);
      guide.setAttribute("opacity", "1");
      focusDot.setAttribute("cx", point.x);
      focusDot.setAttribute("cy", point.y);
      focusDot.setAttribute("opacity", "1");
      tooltip.innerHTML = dauTooltipHTML(row);
      placeTooltip(event.clientX, event.clientY);
    };
    overlay.addEventListener("pointermove", onMove);
    overlay.addEventListener("pointerdown", onMove);
    overlay.addEventListener("pointerleave", () => {
      guide.setAttribute("opacity", "0");
      focusDot.setAttribute("opacity", "0");
      hideTooltip();
    });
    svg.appendChild(overlay);
    container.appendChild(svg);
  }

  function renderTrendInsight(daily, avgDau, peak) {
    const box = $("trendInsight");
    clearNode(box);
    if (!daily.length) return;
    const peakLift = avgDau > 0 ? ((peak.dau - avgDau) / avgDau) * 100 : 0;
    const parts = [
      "区间日均 DAU ",
      ["strong", fmtInt(Math.round(avgDau))],
      "，峰值出现在 ",
      ["strong", `${dateCN(peak.date)}（${weekday(peak.date)}）`],
      "，达到 ",
      ["strong", fmtInt(peak.dau)],
      peakLift >= 0.05 ? "，较日均高 " : "，与日均基本持平",
    ];
    if (peakLift >= 0.05) parts.push(["strong", `${peakLift.toFixed(1)}%`], "。");
    parts.push("日活按上海自然日对有效用户去重计数。");
    parts.forEach((part) => {
      if (Array.isArray(part)) {
        const strong = document.createElement("strong");
        strong.textContent = part[1];
        box.appendChild(strong);
      } else {
        box.appendChild(document.createTextNode(part));
      }
    });
  }

  function renderDailyTable(daily) {
    const tbody = $("dailyTable").querySelector("tbody");
    clearNode(tbody);
    daily.forEach((row) => {
      const tr = document.createElement("tr");
      [
        `${dateCN(row.date)} ${weekday(row.date)}`,
        fmtInt(row.dau),
        fmtInt(row.event_count),
        Number(row.events_per_active_user).toFixed(2),
      ].forEach((value) => {
        const td = document.createElement("td");
        td.textContent = value;
        tr.appendChild(td);
      });
      tbody.appendChild(tr);
    });
  }

  /* Event type donut ---------------------------------------------------- */
  function renderTypeDonut(eventTypes) {
    const container = $("typeDonut");
    const legend = $("typeLegend");
    clearNode(container);
    clearNode(legend);
    const total = EVENT_ORDER.reduce((sum, key) => sum + (eventTypes[key] || 0), 0);
    const items = EVENT_ORDER.map((key) => ({ key, count: eventTypes[key] || 0, ...EVENT_META[key] }));
    const size = 180;
    const radius = 65;
    const center = size / 2;
    const stroke = 23;
    const circumference = 2 * Math.PI * radius;
    const svg = svgEl("svg", { viewBox: `0 0 ${size} ${size}`, "aria-hidden": "true" });
    svg.appendChild(svgEl("circle", {
      cx: center, cy: center, r: radius, fill: "none", stroke: "#f0f3f8", "stroke-width": stroke,
    }));
    if (total > 0) {
      const gap = items.filter((item) => item.count > 0).length > 1 ? 2.1 : 0;
      let offset = 0;
      items.forEach((item) => {
        if (item.count <= 0) return;
        const length = (item.count / total) * circumference;
        const visible = Math.max(length - gap, 0.7);
        const segment = svgEl("circle", {
          cx: center, cy: center, r: radius, fill: "none", stroke: item.color, "stroke-width": stroke,
          "stroke-dasharray": `${visible.toFixed(3)} ${(circumference - visible).toFixed(3)}`,
          "stroke-dashoffset": (-offset).toFixed(3),
          transform: `rotate(-90 ${center} ${center})`,
        });
        segment.setAttribute("class", "donut-seg");
        const title = svgEl("title", {}, `${item.label}：${fmtInt(item.count)} 条（${((item.count / total) * 100).toFixed(1)}%）`);
        segment.appendChild(title);
        svg.appendChild(segment);
        offset += length;
      });
    }
    svg.appendChild(svgEl("text", {
      x: center, y: center - 3, "text-anchor": "middle", "font-size": 27,
      "class": "donut-center-value",
    }, fmtCompact(total)));
    svg.appendChild(svgEl("text", {
      x: center, y: center + 17, "text-anchor": "middle", "font-size": 10.5,
      "class": "donut-center-label",
    }, "有效事件"));
    container.appendChild(svg);

    items.forEach((item) => {
      const share = total > 0 ? (item.count / total) * 100 : 0;
      const row = document.createElement("div");
      row.className = "legend-item";
      const swatch = document.createElement("i");
      swatch.className = "legend-swatch";
      swatch.style.setProperty("--c", item.color);
      const name = document.createElement("span");
      name.className = "legend-name";
      name.textContent = item.label;
      const code = document.createElement("small");
      code.textContent = item.key;
      name.appendChild(code);
      const value = document.createElement("span");
      value.className = "legend-value";
      value.textContent = share.toFixed(1) + "%";
      const count = document.createElement("small");
      count.textContent = fmtCompact(item.count) + " 条";
      value.appendChild(count);
      row.append(swatch, name, value);
      legend.appendChild(row);
    });
  }

  /* Hourly bars --------------------------------------------------------- */
  function renderHourly(hours) {
    const container = $("hourlyChart");
    clearNode(container);
    hideTooltip();
    const total = hours.reduce((sum, value) => sum + value, 0);
    const peakCount = Math.max(...hours);
    const peakHour = hours.indexOf(peakCount);
    setText("hourPeakBadge", total > 0 ? `高峰 ${String(peakHour).padStart(2, "0")}:00 · ${((peakCount / total) * 100).toFixed(1)}%` : "暂无数据");

    const note = $("hourlyNote");
    if (total > 0) {
      const quiet = hours.slice(0, 6).reduce((sum, value) => sum + value, 0);
      const evening = hours.slice(18, 23).reduce((sum, value) => sum + value, 0);
      note.textContent = `事件量最高的时段为 ${String(peakHour).padStart(2, "0")}:00–${String(peakHour).padStart(2, "0")}:59，占区间有效事件 ${((peakCount / total) * 100).toFixed(1)}%；18–22 时合计占 ${((evening / total) * 100).toFixed(1)}%，00–05 时仅占 ${((quiet / total) * 100).toFixed(1)}%。`;
    } else {
      note.textContent = "所选区间暂无有效事件。";
    }

    const w = Math.max(280, Math.round(container.clientWidth || 600));
    const h = Math.max(180, Math.round(container.clientHeight || 220));
    const margin = { top: 14, right: 8, bottom: 26, left: 42 };
    const plotW = w - margin.left - margin.right;
    const plotH = h - margin.top - margin.bottom;
    const yMax = niceCeil(Math.max(peakCount, 1) * 1.08, 3);
    const yAt = (value) => margin.top + plotH - (value / yMax) * plotH;
    const baseline = margin.top + plotH;
    const svg = svgEl("svg", { viewBox: `0 0 ${w} ${h}`, width: w, height: h, "aria-hidden": "true" });
    const defs = svgEl("defs");
    const normalGrad = svgEl("linearGradient", { id: "hourGrad", x1: 0, y1: 0, x2: 0, y2: 1 });
    normalGrad.append(
      svgEl("stop", { offset: "0%", "stop-color": "#3f7ff5" }),
      svgEl("stop", { offset: "100%", "stop-color": "#6db6f4" }),
    );
    const peakGrad = svgEl("linearGradient", { id: "hourPeakGrad", x1: 0, y1: 0, x2: 0, y2: 1 });
    peakGrad.append(
      svgEl("stop", { offset: "0%", "stop-color": "#f3a51c" }),
      svgEl("stop", { offset: "100%", "stop-color": "#f7cc71" }),
    );
    defs.append(normalGrad, peakGrad);
    svg.appendChild(defs);

    for (let i = 0; i <= 3; i += 1) {
      const value = (yMax / 3) * i;
      const y = yAt(value);
      svg.appendChild(svgEl("line", {
        x1: margin.left, x2: margin.left + plotW, y1: y, y2: y,
        stroke: i === 0 ? "#dfe6f0" : "#edf1f7", "stroke-width": 1,
      }));
      svg.appendChild(svgEl("text", {
        x: margin.left - 8, y: y + 3.5, "text-anchor": "end", fill: "#94a3b8", "font-size": 10,
      }, fmtAxis(value)));
    }

    const step = plotW / 24;
    const barW = Math.max(4, Math.min(22, step * 0.64));
    hours.forEach((count, hour) => {
      const x = margin.left + hour * step + (step - barW) / 2;
      const y = yAt(count);
      const height = Math.max(0, baseline - y);
      const bar = svgEl("rect", {
        x, y, width: barW, height,
        rx: Math.min(4.5, barW / 2.3), fill: hour === peakHour && count > 0 ? "url(#hourPeakGrad)" : "url(#hourGrad)",
        opacity: count > 0 ? 1 : 0.25,
      });
      bar.style.cursor = "default";
      bar.addEventListener("pointermove", (event) => {
        if (count <= 0) { hideTooltip(); return; }
        tooltip.innerHTML = [
          `<span class="tt-date">${String(hour).padStart(2, "0")}:00–${String(hour).padStart(2, "0")}:59</span>`,
          `<div class="tt-row"><span class="tt-label"><i class="tt-dot"></i>有效事件量</span><span class="tt-value">${fmtInt(count)}</span></div>`,
          `<div class="tt-row"><span class="tt-label">占区间事件</span><span class="tt-value">${((count / total) * 100).toFixed(2)}%</span></div>`,
        ].join("");
        placeTooltip(event.clientX, event.clientY);
      });
      bar.addEventListener("pointerleave", hideTooltip);
      svg.appendChild(bar);
    });
    for (let hour = 0; hour < 24; hour += 3) {
      svg.appendChild(svgEl("text", {
        x: margin.left + hour * step + step / 2, y: h - 5,
        "text-anchor": "middle", fill: "#8fa0b6", "font-size": 10,
      }, String(hour).padStart(2, "0")));
    }
    container.appendChild(svg);
  }

  /* Channel contribution ----------------------------------------------- */
  function renderChannels(channels) {
    const container = $("channelBars");
    clearNode(container);
    const total = CHANNEL_ORDER.reduce((sum, key) => sum + (channels[key] || 0), 0);
    const items = CHANNEL_ORDER.map((key) => ({ key, count: channels[key] || 0, ...CHANNEL_META[key] }))
      .filter((item) => item.count > 0 || item.key !== "unknown");
    const maxCount = Math.max(...items.map((item) => item.count), 1);
    items.forEach((item) => {
      const share = total > 0 ? (item.count / total) * 100 : 0;
      const row = document.createElement("div");
      row.className = "channel-item";
      row.style.setProperty("--c", item.color);
      const top = document.createElement("div");
      top.className = "channel-top";
      const name = document.createElement("span");
      name.className = "channel-name";
      const dot = document.createElement("i");
      const label = document.createTextNode(item.label);
      const code = document.createElement("small");
      code.textContent = item.key;
      name.append(dot, label, code);
      const value = document.createElement("span");
      value.className = "channel-value";
      value.textContent = share.toFixed(1) + "%";
      const count = document.createElement("small");
      count.textContent = fmtInt(item.count) + " 条";
      value.appendChild(count);
      top.append(name, value);
      const track = document.createElement("div");
      track.className = "channel-track";
      const fill = document.createElement("div");
      fill.className = "channel-fill";
      track.appendChild(fill);
      row.append(top, track);
      container.appendChild(row);
      window.requestAnimationFrame(() => {
        fill.style.width = `${(item.count / maxCount) * 100}%`;
      });
    });
  }

  /* Quality and lineage ------------------------------------------------ */
  function renderQuality(quality) {
    const raw = quality.raw_rows;
    const valid = quality.valid_events;
    const duplicates = quality.duplicate_rows_removed;
    const rejected = quality.rejected_rows;
    const counts = quality.reject_reason_counts || {};
    const rejectTotal = rejected || 0;
    const pct = (value) => (raw > 0 ? (value / raw) * 100 : 0);
    $("flowValid").style.width = pct(valid).toFixed(3) + "%";
    $("flowDup").style.width = pct(duplicates).toFixed(3) + "%";
    $("flowReject").style.width = pct(rejected).toFixed(3) + "%";
    setText("flowValidCount", fmtInt(valid));
    setText("flowDupCount", fmtInt(duplicates));
    setText("flowRejectCount", fmtInt(rejected));
    setText("railRaw", fmtInt(raw) + " 行");
    setText("railDedup", fmtInt(raw - duplicates) + " 条待检");
    setText("railValid", fmtInt(valid) + " 条有效");
    setText("railDau", `${quality.active_days} 天 · ${fmtInt(quality.valid_users)} 人`);
    setText("qRaw", fmtInt(raw));
    setText("qEvaluated", fmtInt(raw - duplicates));
    setText("qUsers", fmtInt(quality.valid_users));
    setText("qConflicts", fmtInt(quality.conflicting_event_ids));
    setText("qualityBadge", `全量 ${quality.active_days} 天 · 有效率 ${Number(quality.valid_rate_percent).toFixed(2)}%`);
    setText("qualityNoteText", `行数守恒：${fmtInt(raw)} 条原始记录 = ${fmtInt(duplicates)} 条重复删除 + ${fmtInt(rejected)} 条规则拒绝 + ${fmtInt(valid)} 条有效事件。涉及重复的 ID 共 ${fmtInt(quality.duplicate_event_ids)} 个，其中内容冲突 ${fmtInt(quality.conflicting_event_ids)} 个。`);

    const container = $("reasonBars");
    clearNode(container);
    const maxCount = Math.max(...REASON_META.map((reason) => counts[reason.key] || 0), 0);
    REASON_META.forEach((reason) => {
      const count = counts[reason.key] || 0;
      const row = document.createElement("div");
      row.className = "reason-item";
      row.style.setProperty("--reason-color", reason.color);
      const top = document.createElement("div");
      top.className = "reason-top";
      const label = document.createElement("span");
      label.className = "reason-label";
      const dot = document.createElement("i");
      label.append(dot, document.createTextNode(reason.label));
      const code = document.createElement("small");
      code.textContent = reason.code;
      label.appendChild(code);
      const numbers = document.createElement("span");
      numbers.className = "reason-numbers";
      numbers.textContent = fmtInt(count);
      const share = document.createElement("small");
      share.textContent = rejectTotal > 0 ? `占拒绝 ${((count / rejectTotal) * 100).toFixed(1)}%` : "占拒绝 0.0%";
      numbers.appendChild(share);
      top.append(label, numbers);
      const track = document.createElement("div");
      track.className = "reason-track";
      const fill = document.createElement("div");
      fill.className = "reason-fill";
      track.appendChild(fill);
      row.append(top, track);
      container.appendChild(row);
      const width = maxCount > 0 ? (count / maxCount) * 100 : 0;
      window.requestAnimationFrame(() => { fill.style.width = width.toFixed(2) + "%"; });
    });
  }

  function renderMeta(quality) {
    const meta = state.payload.meta;
    setText("navVersion", meta.version || "1.0.0");
    setText("tzChip", "时区 · " + (meta.timezone || "Asia/Shanghai"));
    setText("footerRun", `成功运行 · ${meta.run_id}`);
    const digest = meta.source_sha256 ? meta.source_sha256.slice(0, 12) + "…" : "—";
    setText("footerMeta", `v${meta.version} · Python ${meta.python} · DuckDB ${meta.duckdb} · 处理 ${fmtDuration(meta.duration_ms)} · 完成于 ${fmtClock(meta.finished_at_utc)} · 输入 ${digest}`);
    document.title = `流析 · 用户行为分析驾驶舱｜${dateDot(state.start)}–${dateDot(state.end)}`;
  }

  /* CSV export ---------------------------------------------------------- */
  function exportCurrentRange() {
    if (!state.payload || !state.view) return;
    const rows = [["date", "dau", "event_count", "events_per_active_user"]];
    state.view.daily.forEach((row) => {
      rows.push([row.date, row.dau, row.event_count, Number(row.events_per_active_user).toFixed(2)]);
    });
    const csv = "\ufeff" + rows.map((row) => row.join(",")).join("\r\n") + "\r\n";
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `dau_${state.start}_${state.end}.csv`;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1200);
    const label = $("exportBtn").querySelector("span");
    const original = label.textContent;
    label.textContent = `已导出 ${rows.length - 1} 天`;
    window.setTimeout(() => { label.textContent = original; }, 1700);
  }

  /* Wiring -------------------------------------------------------------- */
  function wireNavigation() {
    const links = Array.from(document.querySelectorAll(".nav-item"));
    links.forEach((link) => {
      link.addEventListener("click", () => {
        links.forEach((item) => item.classList.toggle("is-active", item === link));
      });
    });
  }

  function init() {
    document.querySelectorAll(".preset-btn").forEach((button) => {
      button.addEventListener("click", () => selectPreset(Number(button.dataset.window)));
    });
    $("startDate").addEventListener("change", () => onDateInput("start"));
    $("endDate").addEventListener("change", () => onDateInput("end"));
    $("refreshBtn").addEventListener("click", loadData);
    $("retryBtn").addEventListener("click", loadData);
    $("exportBtn").addEventListener("click", exportCurrentRange);
    wireNavigation();
    window.addEventListener("resize", debounce(() => {
      if (state.payload && state.view) {
        hideTooltip();
        const avgDau = average(state.view.daily.map((row) => row.dau));
        const peak = state.view.daily.reduce((best, row) => (row.dau > best.dau ? row : best), state.view.daily[0]);
        renderDauChart(state.view.daily, avgDau, peak);
        renderHourly(state.view.hours);
      }
    }, 130));
    window.addEventListener("scroll", hideTooltip, { passive: true });
    loadData();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init, { once: true });
  else init();
})();
