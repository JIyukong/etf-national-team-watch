(() => {
  "use strict";

  const SHARE_UNIT = 1e8;
  const state = { data: null, filtered: [], selectedCode: null };

  const QUALITY_DEFS = [
    { key: "missing_nav", label: "缺失 NAV", code: "missing_nav", tone: "critical", description: "最新份额日没有可用的当日或此前 NAV，净申购估算为“—”，不是 0。" },
    { key: "stale_nav", label: "NAV 陈旧", code: "stale_nav", tone: "warning", description: "用于估算的 NAV 日期早于最新份额日期，金额仅为陈旧净值估算。" },
    { key: "suspected_corporate_action", label: "疑似公司行为", code: "suspected_corporate_action", tone: "critical", description: "相邻有效份额变化超过 ±30%，可能由拆分、合并等公司行为造成，未从数据中删除。" },
    { key: "multi_day_changes", label: "跨多日变化", code: "multi_day", tone: "warning", description: "相邻有效份额日期之间包含多个工作日，不能解释为单日申赎。" },
    { key: "stale_vs_latest_exchange_date", label: "份额日期滞后", code: "stale", tone: "warning", description: "该基金最新份额日期早于全池最新份额日期，汇总不是同一交易日截面。" },
  ];

  function byId(id) {
    return document.getElementById(id);
  }

  function escapeHTML(value) {
    return String(value).replace(/[&<>"']/g, (character) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    })[character]);
  }

  function dash(value) {
    return value === null || value === undefined || String(value).trim() === "" ? "—" : value;
  }

  function textOrDash(value) {
    const safe = dash(value);
    return safe === "—" ? '<span class="na">—</span>' : escapeHTML(safe);
  }

  function toNumber(value) {
    if (value === null || value === undefined || value === "") return null;
    const number = typeof value === "number" ? value : Number(value);
    return Number.isFinite(number) ? number : null;
  }

  function normalizeNegativeZero(value) {
    return Object.is(value, -0) ? 0 : value;
  }

  function decimalPlacesForSmall(value, maximum) {
    if (value === 0 || Math.abs(value) >= 0.0001) return maximum;
    const magnitude = Math.abs(value);
    const needed = Math.max(maximum, 3 - Math.floor(Math.log10(magnitude)));
    return Math.min(14, needed);
  }

  function formatDecimal(value, options = {}) {
    const number = toNumber(value);
    if (number === null) return "—";
    const { minimum = 2, maximum = 4, signed = false } = options;
    const safeNumber = normalizeNegativeZero(number);
    const digits = decimalPlacesForSmall(safeNumber, maximum);
    const formatter = new Intl.NumberFormat("zh-CN", {
      minimumFractionDigits: Math.min(minimum, digits),
      maximumFractionDigits: digits,
      useGrouping: true,
    });
    let output = formatter.format(safeNumber);
    if (safeNumber !== 0 && /^[+−-]?0(?:[.,]0+)?$/.test(output)) {
      output = safeNumber.toExponential(3);
    }
    if (signed && safeNumber > 0) output = `+${output}`;
    return output;
  }

  function formatYi(value, signed = false) {
    const number = toNumber(value);
    return number === null ? "—" : formatDecimal(number / SHARE_UNIT, { minimum: 2, maximum: 4, signed });
  }

  function formatNav(value) {
    return formatDecimal(value, { minimum: 3, maximum: 4 });
  }

  function formatPercent(value) {
    const number = toNumber(value);
    return number === null ? "—" : `${formatDecimal(number, { minimum: 2, maximum: 4 })}%`;
  }

  function formatInteger(value) {
    const number = toNumber(value);
    if (number === null) return "—";
    return new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 0 }).format(number);
  }

  function formatCoverage(covered, total) {
    const left = toNumber(covered);
    const right = toNumber(total);
    return `${left === null ? "—" : formatInteger(left)} / ${right === null ? "—" : formatInteger(right)}`;
  }

  function formatDate(value) {
    if (value === null || value === undefined || value === "") return "—";
    return String(value).slice(0, 10);
  }

  function shortDate(value) {
    const match = String(value || "").match(/^\d{4}-(\d{2})-(\d{2})/);
    return match ? `${match[1]}-${match[2]}` : formatDate(value);
  }

  function formatTimestamp(value) {
    if (value === null || value === undefined || value === "") return "—";
    return String(value).replace("T", " ");
  }

  function localTimestamp(value) {
    const raw = String(value || "");
    if (!/(?:Z|[+-]\d{2}:?\d{2})$/i.test(raw)) return "原始记录未注明时区";
    const date = new Date(raw);
    if (Number.isNaN(date.getTime())) return "浏览器本地时间不可用";
    const formatted = new Intl.DateTimeFormat("zh-CN", {
      year: "numeric", month: "2-digit", day: "2-digit",
      hour: "2-digit", minute: "2-digit", second: "2-digit",
      hour12: false,
    }).format(date);
    const zone = Intl.DateTimeFormat().resolvedOptions().timeZone || "浏览器时区";
    return `本地时间 ${formatted} · ${zone}`;
  }

  function deltaClass(value) {
    const number = toNumber(value);
    if (number === null || number === 0) return number === 0 ? "zero" : "na";
    return number > 0 ? "positive" : "negative";
  }

  function setText(id, value) {
    byId(id).textContent = value === null || value === undefined ? "—" : String(value);
  }

  function setSigned(id, value, formatter) {
    const element = byId(id);
    element.textContent = formatter(value);
    element.classList.remove("positive", "negative", "zero", "is-positive", "is-negative", "is-na");
    const number = toNumber(value);
    if (number === null) element.classList.add("is-na");
    else if (number > 0) element.classList.add("is-positive");
    else if (number < 0) element.classList.add("is-negative");
  }

  function qualityFlags(etf) {
    const latest = etf && etf.latest;
    if (!latest) return [{ code: "no_share_data", label: "暂无份额", tone: "neutral", title: "数据库中没有该 ETF 的份额记录。" }];
    const quality = String(latest.quality || "");
    const flags = [];
    const add = (code, label, tone, title) => flags.push({ code, label, tone, title });

    if (quality.includes("missing_nav")) add("missing_nav", "缺失 NAV", "warning", "没有可用于净申购估算的 NAV。");
    if (quality.includes("stale_nav")) add("stale_nav", "NAV 陈旧", "warning", `NAV 日期：${formatDate(latest.nav_date)}；份额日期：${formatDate(latest.date)}。`);
    if (latest.suspected_corporate_action || quality.includes("suspected_corporate_action")) {
      add("suspected_corporate_action", "疑似公司行为", "critical", "份额较上一有效日变化超过 ±30%，需核查拆分、合并等公司行为。");
    }
    if (latest.multi_day || quality.includes("multi_day")) {
      add("multi_day", "跨多日", "warning", `上一有效份额日：${formatDate(latest.previous_date)}；最新份额日：${formatDate(latest.date)}。`);
    }
    const latestExchangeDate = state.data.summary && state.data.summary.latest_share_date;
    if (latestExchangeDate && latest.date && latest.date !== latestExchangeDate) {
      add("stale", "份额日滞后", "stale", `全池最新份额日：${latestExchangeDate}；本基金：${latest.date}。`);
    }
    if (quality.includes("no_previous_share_date")) {
      add("no_previous_share_date", "无上一有效日", "neutral", "仅有一个有效份额点，无法计算份额变化与净申购。");
    }
    if (quality && quality !== "ok" && flags.length === 0) {
      add(quality, quality, "warning", "保留后端原始质量代码。");
    }
    if (flags.length === 0) add("ok", "核验未见异常", "ok", "按当前后端规则未命中质量警告。");
    return flags;
  }

  function renderTags(flags) {
    return `<div class="quality-tags">${flags.map((flag) => {
      const toneClass = flag.tone === "critical" ? "tag-critical" : flag.tone === "warning" ? "tag-warning" : flag.tone === "stale" ? "tag-stale" : flag.tone === "ok" ? "tag-ok" : "";
      return `<span class="tag ${toneClass}" title="${escapeHTML(flag.title || flag.code)}">${escapeHTML(flag.label || flag.code)}</span>`;
    }).join("")}</div>`;
  }

  function renderMeta() {
    const data = state.data;
    const meta = data.meta || {};
    const summary = data.summary || {};
    const generated = meta.generated_at;
    const time = byId("generated-at");
    time.textContent = formatTimestamp(generated);
    time.dateTime = generated || "";
    byId("generated-local").textContent = generated ? localTimestamp(generated) : "暂无生成时间";
    setText("header-share-date", formatDate(summary.latest_share_date));

    if (meta.proxy_note) byId("proxy-note").textContent = meta.proxy_note;
    if (meta.absence_note) {
      const disclosure = meta.actual_holdings_note ? `${meta.actual_holdings_note} ` : "";
      byId("absence-note").textContent = `${disclosure}${meta.absence_note}`;
    }

    const etfCount = Array.isArray(data.etfs) ? data.etfs.length : 0;
    const withShares = toNumber(summary.with_shares);
    byId("dataset-status").classList.remove("is-pending", "is-error");
    byId("dataset-status").classList.add("is-ready");
    byId("dataset-status").innerHTML = `<i aria-hidden="true"></i>数据已载入 · ${formatInteger(etfCount)} 只 ETF${withShares === null ? "" : ` · ${formatInteger(withShares)} 只有份额`}`;
    renderRunStatus();
  }

  function renderRunStatus() {
    const run = state.data.run;
    const badge = byId("run-status");
    badge.classList.remove("is-pending", "is-ready", "is-error", "is-warning");
    if (!run) {
      badge.classList.add("is-pending");
      badge.innerHTML = '<i aria-hidden="true"></i>运行状态 · 暂无采集记录';
      badge.title = "数据库 runs 表尚无记录；这不代表数据核验全部通过。";
      return;
    }
    const status = String(run.status || "unknown").toLowerCase();
    const labels = { success: "成功", partial: "部分成功", failed: "失败", error: "异常", running: "运行中" };
    const tones = { success: "is-ready", partial: "is-warning", failed: "is-error", error: "is-error", running: "is-pending" };
    badge.classList.add(tones[status] || "is-pending");
    badge.innerHTML = `<i aria-hidden="true"></i>最近采集 · ${escapeHTML(labels[status] || run.status || "未知")}`;
    const details = [
      run.job ? `任务：${run.job}` : "",
      run.message ? `消息：${run.message}` : "",
      run.started_at ? `开始：${formatTimestamp(run.started_at)}` : "",
      run.finished_at ? `结束：${formatTimestamp(run.finished_at)}` : "",
      run.stats ? `统计：${prettyDetails(run.stats)}` : "",
    ].filter(Boolean);
    badge.title = details.join("\n") || "暂无运行详情";
  }

  function renderSummary() {
    const summary = state.data.summary || {};
    const etfs = state.data.etfs;
    const withShares = toNumber(summary.with_shares);
    const etfCount = toNumber(summary.etf_count);

    setText("summary-shares", formatYi(summary.total_shares));
    setSigned("summary-delta", summary.share_delta, formatYi);
    setText("summary-flow-coverage", formatCoverage(summary.net_amount_covered, summary.net_amount_total));
    setSigned("summary-flow", summary.net_amount, formatYi);

    byId("summary-share-coverage").textContent = `${formatCoverage(withShares, etfCount)} 只有份额；合计取各基金最新记录`;

    const deltaCovered = toNumber(summary.share_delta_covered) ?? etfs.filter((etf) => etf.latest && toNumber(etf.latest.share_delta) !== null).length;
    const deltaTotal = toNumber(summary.share_delta_total) ?? withShares;
    let deltaNote = `${formatCoverage(deltaCovered, deltaTotal)} 只有效变化；上期缺失不补零`;
    if (summary.share_delta === null || summary.share_delta === undefined) {
      deltaNote = deltaCovered > 0 && deltaTotal !== null && deltaCovered < deltaTotal
        ? `仅 ${formatCoverage(deltaCovered, deltaTotal)} 覆盖，变化总额不完整，故显示“—”`
        : "暂无完整有效变化，总额不按 0 处理";
    }
    byId("summary-delta-note").textContent = deltaNote;

    const covered = toNumber(summary.net_amount_covered);
    const total = toNumber(summary.net_amount_total);
    let flowNote = "份额变化 × 可得 NAV，不等同实际资金流";
    if (summary.net_amount === null || summary.net_amount === undefined) {
      if (covered === 0) flowNote = "暂无可估算样本，金额不可当作 0";
      else if (covered !== null && total !== null && covered < total) flowNote = `仅 ${formatInteger(covered)} / ${formatInteger(total)} 覆盖，总额不完整，故显示“—”`;
      else flowNote = "净申购总额暂缺，不按 0 处理";
    } else if (covered !== null && total !== null && covered === total) {
      flowNote = `${formatInteger(total)} / ${formatInteger(total)} 全覆盖估算；非实际成交金额`;
    }
    byId("summary-flow-note").textContent = flowNote;
  }

  function renderQuality() {
    const quality = state.data.quality || {};
    byId("quality-grid").innerHTML = QUALITY_DEFS.map((definition) => {
      const count = toNumber(quality[definition.key]);
      const warning = count !== null && count > 0;
      const stateClass = warning ? (definition.tone === "critical" ? "is-critical" : "is-warning") : "";
      return `<article class="quality-card ${stateClass}" title="${escapeHTML(definition.description)}">
        <div class="quality-top"><span class="quality-label">${escapeHTML(definition.label)}</span><span class="quality-value">${count === null ? "—" : formatInteger(count)}<small>${count === null ? "" : "只"}</small></span></div>
        <code class="quality-code">${escapeHTML(definition.code)}</code>
      </article>`;
    }).join("");
  }

  function listTypeLabel(value) {
    if (value === "broad_proxy") return "宽基观察池";
    if (value === "disclosed_national_team") return "披露持仓观察池";
    if (value === "reference_screen_only") return "参考筛选·未确认";
    return value || "";
  }

  function populateIndexFilter() {
    const select = byId("index-filter");
    const current = select.value;
    const indexes = new Set();
    let hasUnspecified = false;
    state.data.etfs.forEach((etf) => {
      const indexName = String(etf.index_name || "").trim();
      if (indexName) indexes.add(indexName);
      else hasUnspecified = true;
    });
    const sorted = Array.from(indexes).sort((a, b) => a.localeCompare(b, "zh-CN"));
    select.innerHTML = "";
    const all = document.createElement("option");
    all.value = "";
    all.textContent = "全部指数";
    select.appendChild(all);
    sorted.forEach((indexName) => {
      const option = document.createElement("option");
      option.value = indexName;
      option.textContent = indexName;
      select.appendChild(option);
    });
    if (hasUnspecified) {
      const option = document.createElement("option");
      option.value = "__UNSPECIFIED__";
      option.textContent = "未注明指数";
      select.appendChild(option);
    }
    if (current && Array.from(select.options).some((option) => option.value === current)) select.value = current;
  }

  function rowHTML(etf) {
    const latest = etf.latest || null;
    const name = etf.name || (latest && latest.name) || "未命名 ETF";
    const indexName = etf.index_name || "未注明指数";
    const historyCount = Array.isArray(etf.history) ? etf.history.length : 0;
    const flags = qualityFlags(etf);
    const delta = latest ? latest.share_delta : null;
    const deltaTitle = latest && latest.previous_date ? `上一有效份额日：${latest.previous_date}` : "没有上一有效份额日";
    const netNote = latest && toNumber(latest.net_amount) !== null && latest.nav_date
      ? `NAV ${formatDate(latest.nav_date)}`
      : latest && String(latest.quality || "").includes("missing_nav") ? "缺 NAV · 未补零" : "暂不可估算";

    return `<tr tabindex="0" data-code="${escapeHTML(etf.code)}" aria-label="查看 ${escapeHTML(name)} ${escapeHTML(etf.code)} 详情">
      <td><span class="fund-code">${textOrDash(etf.code)}</span><span class="fund-name" title="${escapeHTML(name)}">${escapeHTML(name)}</span></td>
      <td><span class="index-name" title="${escapeHTML(indexName)}">${textOrDash(etf.index_name)}</span><span class="exchange-label">${escapeHTML([etf.exchange, listTypeLabel(etf.list_type)].filter(Boolean).join(" · ") || "—")}</span></td>
      <td class="numeric"><span class="cell-main">${latest ? textOrDash(latest.date) : '<span class="na">—</span>'}</span><span class="cell-sub">${formatInteger(historyCount)} 个份额点</span></td>
      <td class="numeric"><span class="cell-main">${latest ? formatYi(latest.shares) : "—"}</span></td>
      <td class="numeric"><span class="cell-main delta-main ${deltaClass(delta)}">${latest ? formatYi(delta, true) : "—"}</span><span class="cell-sub" title="${escapeHTML(deltaTitle)}">${latest && latest.previous_date ? `较 ${escapeHTML(shortDate(latest.previous_date))}` : "无上一有效日"}</span></td>
      <td class="numeric"><span class="cell-main ${deltaClass(latest ? latest.net_amount : null)}">${latest ? formatYi(latest.net_amount, true) : "—"}</span><span class="cell-sub ${netNote.includes("缺 NAV") ? "is-warning" : ""}">${escapeHTML(netNote)}</span></td>
      <td class="numeric"><span class="cell-main">${latest ? formatNav(latest.nav) : "—"}</span><span class="cell-sub">${latest && latest.nav_date ? escapeHTML(formatDate(latest.nav_date)) : "无 NAV 日期"}</span></td>
      <td>${renderTags(flags)}</td>
      <td class="action-col"><svg class="row-arrow" aria-hidden="true"><use href="#i-arrow"></use></svg></td>
    </tr>`;
  }

  function applyFilters() {
    const query = byId("etf-search").value.trim().toLocaleLowerCase("zh-CN");
    const index = byId("index-filter").value;
    state.filtered = state.data.etfs.filter((etf) => {
      const searchable = `${etf.code || ""} ${etf.name || ""}`.toLocaleLowerCase("zh-CN");
      const matchesQuery = !query || searchable.includes(query);
      const matchesIndex = !index || (index === "__UNSPECIFIED__" ? !etf.index_name : etf.index_name === index);
      return matchesQuery && matchesIndex;
    });
    byId("etf-rows").innerHTML = state.filtered.map(rowHTML).join("");
    byId("table-empty").hidden = state.filtered.length !== 0;
    byId("filter-count").textContent = `显示 ${formatInteger(state.filtered.length)} / ${formatInteger(state.data.etfs.length)} 只`;
  }

  function prettyDetails(raw) {
    if (raw === null || raw === undefined || raw === "") return "";
    if (typeof raw === "object") {
      try {
        return JSON.stringify(raw, null, 2);
      } catch (_error) {
        return String(raw);
      }
    }
    const text = String(raw);
    try {
      return JSON.stringify(JSON.parse(text), null, 2);
    } catch (_error) {
      return text;
    }
  }

  function renderChecks() {
    const checks = Array.isArray(state.data.checks) ? state.data.checks : [];
    byId("check-rows").innerHTML = checks.map((check) => {
      const valid = check.valid;
      const validClass = valid === 1 || valid === true ? "valid-true" : valid === 0 || valid === false ? "valid-false" : "valid-null";
      const validText = valid === 1 || valid === true ? "通过" : valid === 0 || valid === false ? "未通过" : valid === null || valid === undefined ? "未判定" : String(valid);
      const details = prettyDetails(check.details);
      const compact = details.replace(/\s+/g, " ").trim();
      const detailCell = details
        ? `<div class="check-details"><div class="detail-json" title="${escapeHTML(compact)}">${escapeHTML(compact)}</div>${compact.length > 110 ? `<details><summary>展开完整 JSON</summary><pre class="detail-json">${escapeHTML(details)}</pre></details>` : ""}</div>`
        : '<span class="na">—</span>';
      return `<tr>
        <td class="numeric"><span class="mono">${textOrDash(formatTimestamp(check.created_at))}</span></td>
        <td class="mono">${textOrDash(check.code)}</td>
        <td class="mono">${textOrDash(check.check_date)}</td>
        <td><span class="check-type">${textOrDash(check.check_type)}</span></td>
        <td><span class="valid-pill ${validClass}">${escapeHTML(validText)}</span></td>
        <td>${detailCell}</td>
      </tr>`;
    }).join("");
    byId("checks-empty").hidden = checks.length !== 0;
  }

  function chartPoints(history) {
    if (!Array.isArray(history)) return [];
    return history.map((item) => {
      if (Array.isArray(item)) return { date: item[0], shares: toNumber(item[1]) };
      if (item && typeof item === "object") return { date: item.trade_date || item.date, shares: toNumber(item.shares) };
      return { date: null, shares: null };
    }).filter((point) => point.shares !== null);
  }

  function buildShareChart(history) {
    const points = chartPoints(history);
    if (points.length === 0) return '<div class="chart-empty">暂无份额历史；缺失记录不会被绘制成 0。</div>';

    const width = 960;
    const height = 300;
    const margin = { top: 20, right: 24, bottom: 36, left: 68 };
    const plotWidth = width - margin.left - margin.right;
    const plotHeight = height - margin.top - margin.bottom;
    const values = points.map((point) => point.shares / SHARE_UNIT);
    let minimum = Math.min(...values);
    let maximum = Math.max(...values);
    if (minimum === maximum) {
      const pad = minimum === 0 ? 1 : Math.abs(minimum) * 0.08;
      minimum = Math.max(0, minimum - pad);
      maximum += pad;
    } else {
      const pad = (maximum - minimum) * 0.12;
      minimum = Math.max(0, minimum - pad);
      maximum += pad;
    }
    const range = maximum - minimum || 1;
    const xAt = (index) => margin.left + (points.length === 1 ? plotWidth / 2 : index / (points.length - 1) * plotWidth);
    const yAt = (value) => margin.top + (maximum - value) / range * plotHeight;

    let grid = "";
    for (let index = 0; index <= 4; index += 1) {
      const value = maximum - range * index / 4;
      const y = yAt(value);
      grid += `<line class="chart-grid" x1="${margin.left}" y1="${y.toFixed(2)}" x2="${width - margin.right}" y2="${y.toFixed(2)}"></line>`;
      grid += `<text class="chart-axis-text" x="${margin.left - 10}" y="${(y + 3).toFixed(2)}" text-anchor="end">${escapeHTML(formatDecimal(value, { minimum: 0, maximum: 2 }))}</text>`;
    }

    const coordinates = values.map((value, index) => [xAt(index), yAt(value)]);
    const linePath = coordinates.map(([x, y], index) => `${index === 0 ? "M" : "L"}${x.toFixed(2)},${y.toFixed(2)}`).join(" ");
    const areaPath = `${linePath} L${coordinates[coordinates.length - 1][0].toFixed(2)},${(margin.top + plotHeight).toFixed(2)} L${coordinates[0][0].toFixed(2)},${(margin.top + plotHeight).toFixed(2)} Z`;

    const tickIndexes = Array.from(new Set([0, Math.floor((points.length - 1) / 2), points.length - 1]));
    const xLabels = tickIndexes.map((index) => {
      const anchor = index === 0 ? "start" : index === points.length - 1 ? "end" : "middle";
      return `<text class="chart-axis-text" x="${xAt(index).toFixed(2)}" y="${height - 10}" text-anchor="${anchor}">${escapeHTML(shortDate(points[index].date))}</text>`;
    }).join("");

    const hitAreas = points.map((point, index) => {
      const [x, y] = coordinates[index];
      const radius = Math.max(5, Math.min(12, plotWidth / points.length / 2));
      const label = `${formatDate(point.date)} · ${formatYi(point.shares)} 亿份`;
      return `<circle class="chart-hit" cx="${x.toFixed(2)}" cy="${y.toFixed(2)}" r="${radius}"><title>${escapeHTML(label)}</title></circle>`;
    }).join("");
    const last = coordinates[coordinates.length - 1];
    const description = `${formatDate(points[0].date)} 至 ${formatDate(points[points.length - 1].date)}，共 ${points.length} 个份额点，单位亿份。`;

    return `<div class="chart-wrap"><svg class="share-chart" viewBox="0 0 ${width} ${height}" role="img" aria-label="${escapeHTML(description)}" xmlns="http://www.w3.org/2000/svg">
      <title>${escapeHTML(description)}</title>
      <desc>折线按有效份额日期顺序连接，纵轴为亿份；悬停透明数据点可查看日期和份额。</desc>
      ${grid}
      <path class="chart-area" d="${areaPath}"></path>
      <path class="chart-line" d="${linePath}"></path>
      ${xLabels}
      <circle class="chart-point" cx="${last[0].toFixed(2)}" cy="${last[1].toFixed(2)}" r="3.5"></circle>
      ${hitAreas}
    </svg></div>`;
  }

  function holderRows(holders) {
    if (!Array.isArray(holders) || holders.length === 0) {
      return '<div class="chart-empty">暂无已导入的定期报告前十持有人。空白不代表未被持有，也不能据此推断清仓。</div>';
    }
    const sorted = holders.slice().sort((a, b) => {
      const dateCompare = String(b.report_date || "").localeCompare(String(a.report_date || ""));
      return dateCompare || (toNumber(a.rank) || 0) - (toNumber(b.rank) || 0);
    });
    return `<div class="table-frame" tabindex="0" role="region" aria-label="披露持有人表格，可横向滚动"><table class="data-table holder-table">
      <thead><tr><th scope="col">报告期</th><th scope="col" class="numeric">排名</th><th scope="col">持有人全称</th><th scope="col">分组</th><th scope="col" class="numeric">持有份额<br><span>亿份</span></th><th scope="col" class="numeric">占基金份额</th></tr></thead>
      <tbody>${sorted.map((holder) => `<tr>
        <td><span class="holder-report">${textOrDash(holder.report_date)}</span><span class="cell-sub">${textOrDash((holder.sources || [holder.source]).join(" + "))}</span></td>
        <td class="numeric mono">${textOrDash(holder.rank)}</td>
        <td class="holder-name">${textOrDash(holder.holder_name)}${(holder.aliases || []).length ? `<span class="cell-sub">别名：${escapeHTML(holder.aliases.join(" / "))}</span>` : ""}</td>
        <td><span class="holder-group">${textOrDash(holder.holder_group)}</span></td>
        <td class="numeric mono">${formatYi(holder.hold_amount)}</td>
        <td class="numeric mono">${formatPercent(holder.hold_ratio)}</td>
      </tr>`).join("")}</tbody>
    </table></div>`;
  }

  function infoItem(label, value, mono = false) {
    return `<div class="info-item"><dt>${escapeHTML(label)}</dt><dd class="${mono ? "mono" : ""}" title="${escapeHTML(value)}">${value === null || value === undefined || value === "" ? '<span class="na">—</span>' : escapeHTML(value)}</dd></div>`;
  }

  function openDetail(code) {
    const etf = state.data.etfs.find((item) => String(item.code) === String(code));
    if (!etf) return;
    state.selectedCode = code;
    const latest = etf.latest || {};
    const name = etf.name || latest.name || "未命名 ETF";
    byId("dialog-title").textContent = name;
    byId("dialog-subtitle").textContent = `${etf.code || "—"} · ${etf.index_name || "未注明指数"} · ${etf.exchange || "交易所未注明"}`;

    const history = Array.isArray(etf.history) ? etf.history : [];
    const points = chartPoints(history);
    const range = points.length ? `${formatDate(points[0].date)} — ${formatDate(points[points.length - 1].date)}` : "暂无历史区间";
    const flags = qualityFlags(etf);

    byId("dialog-content").innerHTML = `
      <section class="detail-section">
        <h3 class="detail-section-title"><span>基本信息</span><span>UNIVERSE / DISCLOSURE</span></h3>
        <dl class="info-grid">
          ${infoItem("基金代码", etf.code, true)}
          ${infoItem("交易所", etf.exchange, true)}
          ${infoItem("跟踪指数", etf.index_name)}
          ${infoItem("观察池类型", listTypeLabel(etf.list_type))}
          ${infoItem("入池证据报告期", formatDate(etf.evidence_report_date), true)}
          ${infoItem("入池证据持有人", etf.evidence_holder_name)}
          ${infoItem("来源", etf.source, true)}
          ${infoItem("档案更新时间", formatTimestamp(etf.updated_at), true)}
        </dl>
      </section>

      <section class="detail-section">
        <h3 class="detail-section-title"><span>最新份额与估算</span><span>${escapeHTML(formatDate(latest.date))}</span></h3>
        <div class="snapshot-grid">
          <div class="snapshot-item"><span>最新份额 / 亿份</span><strong>${formatYi(latest.shares)}</strong><small>${escapeHTML(formatDate(latest.date))}</small></div>
          <div class="snapshot-item"><span>份额变化 / 亿份</span><strong class="${deltaClass(latest.share_delta)}">${formatYi(latest.share_delta, true)}</strong><small>上一有效日 ${escapeHTML(formatDate(latest.previous_date))}</small></div>
          <div class="snapshot-item"><span>净申购估算 / 亿元</span><strong class="${deltaClass(latest.net_amount)}">${formatYi(latest.net_amount, true)}</strong><small>缺少 NAV 时为“—”，不补零</small></div>
          <div class="snapshot-item"><span>NAV</span><strong>${formatNav(latest.nav)}</strong><small>日期 ${escapeHTML(formatDate(latest.nav_date))}</small></div>
        </div>
        <div style="margin-top:10px">${renderTags(flags)}</div>
      </section>

      <section class="detail-section">
        <h3 class="detail-section-title"><span>份额走势</span><span>${escapeHTML(range)} · ${formatInteger(points.length)} 点 · 亿份</span></h3>
        ${buildShareChart(history)}
      </section>

      <section class="detail-section">
        <h3 class="detail-section-title"><span>定期报告前十持有人（完整名单）</span><span>报告期 / 排名 / 全称 / 份额 / 占比</span></h3>
        ${holderRows(etf.disclosed_holders)}
        <p class="holders-note">保留前十名全部持有人；“分组”为空只表示未自动识别为既定国家队组别。主要来自半年报、年报，“上期前十未见”不等于清仓；披露份额不代表每日完整持仓。</p>
      </section>`;

    const dialog = byId("etf-dialog");
    if (typeof dialog.showModal === "function") {
      if (!dialog.open) dialog.showModal();
      dialog.scrollTop = 0;
    }
  }

  function bindEvents() {
    byId("etf-search").addEventListener("input", applyFilters);
    byId("index-filter").addEventListener("change", applyFilters);
    byId("reset-filters").addEventListener("click", () => {
      byId("etf-search").value = "";
      byId("index-filter").value = "";
      applyFilters();
      byId("etf-search").focus();
    });

    byId("etf-rows").addEventListener("click", (event) => {
      const row = event.target.closest("tr[data-code]");
      if (row) openDetail(row.dataset.code);
    });
    byId("etf-rows").addEventListener("keydown", (event) => {
      if (event.target !== event.currentTarget && event.target.matches("tr[data-code]") && (event.key === "Enter" || event.key === " ")) {
        event.preventDefault();
        openDetail(event.target.dataset.code);
      }
    });

    const dialog = byId("etf-dialog");
    byId("dialog-close").addEventListener("click", () => dialog.close());
    dialog.addEventListener("click", (event) => {
      if (event.target === dialog) dialog.close();
    });
    dialog.addEventListener("close", () => { state.selectedCode = null; });
  }

  function showError(message) {
    byId("dashboard").hidden = true;
    const error = byId("data-error");
    error.hidden = false;
    byId("error-message").textContent = message;
    const status = byId("dataset-status");
    status.classList.remove("is-pending", "is-ready");
    status.classList.add("is-error");
    status.innerHTML = '<i aria-hidden="true"></i>数据不可用';
    const runStatus = byId("run-status");
    runStatus.classList.remove("is-pending", "is-ready", "is-warning");
    runStatus.classList.add("is-error");
    runStatus.innerHTML = '<i aria-hidden="true"></i>运行状态不可用';
    runStatus.title = "看板数据未载入，无法读取最近采集运行记录。";
  }

  function renderSources() {
    const target = byId("source-list");
    target.innerHTML = (state.data.sources || []).map((source) => `
      <div class="source-item">
        <a href="${escapeHTML(source.url)}" target="_blank" rel="noreferrer">${escapeHTML(source.name)}</a>
        <p>${escapeHTML(source.usage || "")}</p>
        ${source.commit ? `<code>${escapeHTML(source.commit.slice(0, 12))}</code>` : ""}
      </div>`).join("");
  }

  function init() {
    const data = window.ETF_WATCH_DATA;
    if (!data || typeof data !== "object" || Array.isArray(data)) {
      showError("未检测到 window.ETF_WATCH_DATA。请确认已生成并正确加载 web/data/data.js；本页面不会使用演示数值替代。");
      return;
    }
    if (!Array.isArray(data.etfs)) {
      showError("数据文件缺少 etfs 数组，结构与 build_dashboard 返回值不一致。请重新导出 data.js；本页面不会补造基金或数值。");
      return;
    }

    state.data = data;
    try {
      renderMeta();
      renderSummary();
      renderQuality();
      populateIndexFilter();
      applyFilters();
      renderChecks();
      renderSources();
      bindEvents();
      byId("dashboard").hidden = false;
    } catch (error) {
      console.error("ETF dashboard render failed:", error);
      showError(`数据渲染失败：${error.message || "未知结构错误"}。请检查 data.js 是否由最新 build_dashboard 导出。`);
    }
  }

  init();
})();
