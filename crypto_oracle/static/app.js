(() => {
  "use strict";

  const state = {
    symbol: "BTC",
    currency: "USD",
    report: null,
    rangeDays: 0,
    btMode: "short_term",
    newsFilter: "all",
    showSma: true,
    showTrades: true,
    showShocks: true,
    logScale: false,
    searchTimer: null,
  };

  const CCY_SYM = { USD: "$", INR: "₹", EUR: "€", GBP: "£" };
  const $ = (id) => document.getElementById(id);

  function fmtPrice(val, ccy = state.currency) {
    if (val === null || val === undefined || Number.isNaN(Number(val))) return "—";
    const n = Number(val);
    const sym = CCY_SYM[ccy] || `${ccy} `;
    let dec = 2;
    if (Math.abs(n) < 0.1) dec = 6;
    else if (Math.abs(n) < 1) dec = 4;
    else if (Math.abs(n) < 25) dec = 3;
    const locale = ccy === "INR" ? "en-IN" : "en-US";
    return `${sym}${n.toLocaleString(locale, { minimumFractionDigits: dec, maximumFractionDigits: dec })}`;
  }

  function fmtPct(val, digits = 2) {
    if (val === null || val === undefined || Number.isNaN(Number(val))) return "—";
    const n = Number(val);
    return `${n >= 0 ? "+" : ""}${n.toFixed(digits)}%`;
  }

  function pctClass(val) {
    if (val === null || val === undefined) return "";
    return Number(val) >= 0 ? "pos" : "neg";
  }

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function actionBadgeClass(action) {
    if (action === "ACCUMULATE" || action === "BUY_DIP") return "bg-pos";
    if (action === "STAGED_DCA" || action === "CAUTIOUS_ENTRY") return "bg-warn";
    if (action === "AVOID" || action === "HOLD_OR_TRIM") return "bg-neg";
    return "bg-neu";
  }

  function riskTierClass(tier) {
    if (tier === "LOW") return "bg-pos pos";
    if (tier === "MODERATE") return "bg-neu";
    if (tier === "ELEVATED") return "bg-warn warn";
    return "bg-neg neg";
  }

  async function loadAnalysis(symbol, refresh = false) {
    const cleanSym = (symbol || "BTC").trim().toUpperCase();
    state.symbol = cleanSym;
    $("symbol-input").value = cleanSym;
    $("error-banner").classList.add("hidden");
    $("loading-panel").classList.remove("hidden");
    $("dashboard").classList.add("hidden");

    document.querySelectorAll(".coin-chip").forEach((b) => {
      b.classList.toggle("active", b.dataset.symbol === cleanSym);
    });

    try {
      const url = `/api/analyze/${encodeURIComponent(cleanSym)}?currency=${encodeURIComponent(state.currency)}&refresh=${refresh}`;
      const res = await fetch(url);
      const ct = (res.headers.get("content-type") || "").toLowerCase();
      let data = null;
      if (ct.includes("application/json")) {
        data = await res.json();
      } else {
        const text = await res.text();
        if (!res.ok) {
          throw new Error(`HTTP ${res.status}: ${text.slice(0, 140) || res.statusText}`);
        }
        throw new Error(`Unexpected non-JSON response (${ct || "unknown"})`);
      }
      if (!res.ok) {
        throw new Error((data && data.detail) || `Request failed (${res.status})`);
      }
      state.report = data;
      renderAll();
      $("loading-panel").classList.add("hidden");
      $("dashboard").classList.remove("hidden");
      // Draw canvases after layout is visible
      requestAnimationFrame(() => {
        drawPriceChart();
        drawEquityChart();
        drawFngChart();
      });
    } catch (err) {
      $("loading-panel").classList.add("hidden");
      if (state.report) {
        $("dashboard").classList.remove("hidden");
      }
      $("error-banner").textContent = `Could not analyze ${cleanSym}: ${err.message}`;
      $("error-banner").classList.remove("hidden");
    }
  }

  function renderAll() {
    const r = state.report;
    if (!r) return;
    renderSummary(r);
    renderPlanCard("plan-short", r.short_term_plan, r.currency);
    renderPlanCard("plan-long", r.long_term_plan, r.currency);
    renderTechnicals(r);
    renderBacktests(r);
    renderAnalogs(r);
    renderOracles(r);
    renderSentiment(r);
    renderGeopolitics(r);
    renderFooter(r);
  }

  function renderSummary(r) {
    const a = r.asset;
    $("asset-name").textContent = a.name;
    $("asset-symbol").textContent = a.symbol;
    $("trend-tag").textContent = r.technical_snapshot.trend_regime || "—";
    $("asset-price").textContent = fmtPrice(a.current_price, r.currency);

    const c24 = $("chg-24h");
    c24.textContent = `24h ${fmtPct(a.change_24h_pct)}`;
    c24.className = `chg-pill ${a.change_24h_pct >= 0 ? "bg-pos" : "bg-neg"}`;

    $("history-span").textContent = `${a.history_start} → ${a.history_end} (${a.history_days.toLocaleString()}d)`;
    $("generated-meta").textContent = `FX 1 USD = ${r.fx_rate_usd_to_currency} ${r.currency} · Updated ${new Date(r.generated_at).toLocaleString()}`;

    $("stat-returns").innerHTML =
      `<span class="${pctClass(a.change_7d_pct)}">${fmtPct(a.change_7d_pct, 1)}</span> / ` +
      `<span class="${pctClass(a.change_30d_pct)}">${fmtPct(a.change_30d_pct, 1)}</span> / ` +
      `<span class="${pctClass(a.change_365d_pct)}">${fmtPct(a.change_365d_pct, 1)}</span>`;

    $("stat-ath").innerHTML = `${fmtPrice(a.ath_price, r.currency)} <span class="neg">(${fmtPct(a.drawdown_from_ath_pct, 1)})</span>`;

    const fg = r.sentiment.fear_greed_current;
    const fgCls = fg === null ? "" : fg <= 25 ? "neg" : fg >= 70 ? "pos" : "warn";
    $("stat-fng").innerHTML = fg !== null
      ? `<span class="${fgCls}">${fg}/100</span> <span style="color:var(--ink-muted);font-size:11px">${esc(r.sentiment.fear_greed_label)}</span>`
      : "Unavailable";

    const g = r.geopolitics;
    const gCls = g.risk_index >= 60 ? "neg" : g.risk_index >= 42 ? "warn" : "pos";
    $("stat-geo").innerHTML = `<span class="${gCls}">${g.risk_index.toFixed(0)}/100</span> <span style="color:var(--ink-muted);font-size:11px">${esc(g.risk_tier)}</span>`;
  }

  function renderPlanCard(elId, plan, ccy) {
    const el = $(elId);
    const barColor = plan.confidence_pct >= 62 ? "var(--green)" : plan.confidence_pct >= 45 ? "var(--accent)" : "var(--amber)";
    const factorsHtml = (plan.factor_breakdown || [])
      .map(
        (f) => `
      <div class="factor-row">
        <div>
          <span class="factor-name">${esc(f.factor)}</span>
          <span class="factor-note"> · ${esc(f.note)}</span>
        </div>
        <span class="factor-val ${f.impact >= 0 ? "pos" : "neg"}">${f.impact >= 0 ? "+" : ""}${Number(f.impact).toFixed(1)}</span>
      </div>`
      )
      .join("");

    const rationaleHtml = (plan.rationale || []).map((x) => `<li>${esc(x)}</li>`).join("");
    const risksHtml = (plan.risks || []).map((x) => `<li>${esc(x)}</li>`).join("");

    el.innerHTML = `
      <div class="plan-head">
        <div>
          <h3 class="plan-title">${esc(plan.label)}</h3>
          <div class="plan-meta-line">Composite Score: <strong class="${plan.signal_score >= 0 ? "pos" : "neg"}">${plan.signal_score >= 0 ? "+" : ""}${plan.signal_score.toFixed(1)}</strong> · Hold: ${plan.holding_days_min}–${plan.holding_days_max}d (est ${plan.holding_days_expected}d)</div>
        </div>
        <span class="action-badge ${actionBadgeClass(plan.signal_action)}">${esc(plan.signal_action.replace(/_/g, " "))}</span>
      </div>

      <div class="levels-grid">
        <div class="level-box">
          <div class="level-label">Entry Date Window</div>
          <div class="level-val" style="font-size:13px">${esc(plan.entry_date_start)} → ${esc(plan.entry_date_end)}</div>
          <div class="level-sub">Zone: ${fmtPrice(plan.entry_zone_low, ccy)} – ${fmtPrice(plan.entry_zone_high, ccy)}</div>
        </div>
        <div class="level-box">
          <div class="level-label">Ideal Entry Price</div>
          <div class="level-val" style="color:var(--accent)">${fmtPrice(plan.entry_price, ccy)}</div>
          <div class="level-sub">Max size cap: ${plan.suggested_position_size_pct.toFixed(1)}% of crypto sleeve</div>
        </div>
        <div class="level-box">
          <div class="level-label">Exit Date Window</div>
          <div class="level-val" style="font-size:13px">${esc(plan.exit_date_start)} → ${esc(plan.exit_date_end)}</div>
          <div class="level-sub">Cons: ${fmtPrice(plan.exit_target_conservative, ccy)} · Bull: ${fmtPrice(plan.exit_target_bull, ccy)}</div>
        </div>
        <div class="level-box">
          <div class="level-label">Base Exit Target</div>
          <div class="level-val pos">${fmtPrice(plan.exit_price, ccy)}</div>
          <div class="level-sub">Stop-Loss: <span class="neg">${fmtPrice(plan.stop_loss_price, ccy)}</span></div>
        </div>
      </div>

      <div class="plan-kpis">
        <div class="pkpi"><span>Expected Ret</span><strong class="${pctClass(plan.expected_return_pct)}">${fmtPct(plan.expected_return_pct, 1)}</strong></div>
        <div class="pkpi"><span>Downside Stop</span><strong class="neg">${fmtPct(plan.downside_risk_pct, 1)}</strong></div>
        <div class="pkpi"><span>Risk / Reward</span><strong>${plan.risk_reward_ratio.toFixed(2)}×</strong></div>
        <div class="pkpi"><span>Analog Hit %</span><strong>${plan.probability_positive_pct !== null ? plan.probability_positive_pct.toFixed(1) + "%" : "—"}</strong></div>
      </div>

      <div class="conf-bar-wrap">
        <div class="conf-bar-head">
          <span>Model Confidence (Calibrated OOS + Analogs + Geo Risk)</span>
          <strong class="num">${plan.confidence_pct.toFixed(1)}%</strong>
        </div>
        <div class="bar-track"><div class="bar-fill" style="width:${Math.min(100, plan.confidence_pct)}%; background:${barColor}"></div></div>
      </div>

      <div class="geo-note">${esc(plan.geopolitical_adjustment_note)}</div>

      <div class="plan-section-title">Factor Breakdown</div>
      <div class="factor-list">${factorsHtml}</div>

      <div class="plan-section-title">Analytical Backing</div>
      <ul class="bullet-list">${rationaleHtml}</ul>

      <div class="plan-section-title">Key Risks &amp; Caveats</div>
      <ul class="bullet-list">${risksHtml}</ul>
    `;
  }

  function renderTechnicals(r) {
    const t = r.technical_snapshot;
    const ccy = r.currency;
    const items = [
      ["EMA 20", fmtPrice(t.ema_20, ccy)],
      ["SMA 50", fmtPrice(t.sma_50, ccy)],
      ["SMA 200", fmtPrice(t.sma_200, ccy)],
      ["Mayer Multiple", t.mayer_multiple !== null ? `${t.mayer_multiple.toFixed(2)}×` : "—"],
      ["RSI (14)", t.rsi_14 !== null ? t.rsi_14.toFixed(1) : "—"],
      ["MACD / Hist", t.macd !== null ? `${t.macd.toFixed(2)} (${t.macd_hist >= 0 ? "+" : ""}${t.macd_hist.toFixed(2)})` : "—"],
      ["Bollinger %B", t.bb_pct_b !== null ? t.bb_pct_b.toFixed(2) : "—"],
      ["ATR (14)", t.atr_14 !== null ? `${fmtPrice(t.atr_14, ccy)} (${t.atr_pct}%)` : "—"],
      ["ADX (14)", t.adx_14 !== null ? t.adx_14.toFixed(1) : "—"],
      ["30D / 90D Vol", `${t.vol_30d_pct ?? "—"}% / ${t.vol_90d_pct ?? "—"}%`],
      ["365D Range Pos", t.pos_365d_pct !== null ? `${t.pos_365d_pct}%` : "—"],
      ["Volume Z-Score", t.volume_z30 !== null ? `${t.volume_z30 >= 0 ? "+" : ""}${t.volume_z30.toFixed(2)}σ` : "—"],
    ];
    $("tech-grid").innerHTML = items.map(([k, v]) => `<div class="kv-item"><span class="kv-k">${esc(k)}</span><span class="kv-v">${esc(v)}</span></div>`).join("");

    const c = r.cycle_context;
    const supStr = (t.supports || []).map((x) => fmtPrice(x, ccy)).join(", ");
    const resStr = (t.resistances || []).map((x) => fmtPrice(x, ccy)).join(", ");
    const cItems = [
      ["Cycle Phase", c.phase || "—"],
      ["Historical Bias", c.historical_bias || "—"],
      ["Last BTC Halving", c.last_halving_date || "—"],
      ["Days Since Halving", c.days_since_halving !== null ? `${c.days_since_halving}d` : "—"],
      ["Est. Next Halving", c.next_halving_est || "—"],
      ["Cycle Progress", c.cycle_progress_pct !== undefined ? `${c.cycle_progress_pct}%` : "—"],
      ["Key Supports", supStr || "—"],
      ["Key Resistances", resStr || "—"],
    ];
    $("cycle-grid").innerHTML = cItems.map(([k, v]) => `<div class="kv-item"><span class="kv-k">${esc(k)}</span><span class="kv-v">${esc(v)}</span></div>`).join("");
  }

  function renderMetricsTable(containerId, block) {
    const rows = [block.full, block.in_sample, block.out_of_sample];
    const metrics = [
      ["Date Window", (m) => `${m.start_date} → ${m.end_date}`],
      ["Closed Trades", (m) => `${m.total_trades} (${m.winning_trades}W / ${m.losing_trades}L)`],
      ["Win Rate", (m) => `${m.win_rate_pct.toFixed(1)}%`],
      ["Total Return", (m) => `<span class="${pctClass(m.total_return_pct)}">${fmtPct(m.total_return_pct, 1)}</span>`],
      ["Buy & Hold Ret", (m) => `<span class="${pctClass(m.buy_and_hold_return_pct)}">${fmtPct(m.buy_and_hold_return_pct, 1)}</span>`],
      ["CAGR", (m) => `<span class="${pctClass(m.cagr_pct)}">${fmtPct(m.cagr_pct, 1)}</span>`],
      ["Max Drawdown", (m) => `<span class="neg">${m.max_drawdown_pct.toFixed(1)}%</span> (B&H ${m.buy_and_hold_max_drawdown_pct.toFixed(1)}%)`],
      ["Sharpe / Sortino", (m) => `${m.sharpe_ratio.toFixed(2)} / ${m.sortino_ratio.toFixed(2)}`],
      ["Profit Factor", (m) => (m.profit_factor !== null ? `${m.profit_factor.toFixed(2)}×` : "—")],
      ["Avg Trade / Hold", (m) => `${fmtPct(m.avg_trade_return_pct, 1)} / ${m.avg_hold_days.toFixed(0)}d`],
      ["Time in Market", (m) => `${m.time_in_market_pct.toFixed(1)}%`],
    ];
    let html = `<table><thead><tr><th>Metric</th><th class="num-cell">Full</th><th class="num-cell">In-Sample 70%</th><th class="num-cell">Out-of-Sample 30%</th></tr></thead><tbody>`;
    for (const [label, fn] of metrics) {
      html += `<tr><td>${esc(label)}</td>${rows.map((m) => `<td class="num-cell">${fn(m)}</td>`).join("")}</tr>`;
    }
    html += `</tbody></table>`;
    $(containerId).innerHTML = html;
  }

  function renderBacktests(r) {
    renderMetricsTable("bt-short-table", r.backtests.short_term);
    renderMetricsTable("bt-long-table", r.backtests.long_term);

    $("csv-short-link").href = `/api/analyze/${encodeURIComponent(r.asset.symbol)}/trades.csv?horizon=short_term&currency=${encodeURIComponent(r.currency)}`;
    $("csv-long-link").href = `/api/analyze/${encodeURIComponent(r.asset.symbol)}/trades.csv?horizon=long_term&currency=${encodeURIComponent(r.currency)}`;

    renderTradesTable(r);
  }

  function renderTradesTable(r) {
    const mode = state.btMode;
    const trades = (r.backtests[mode]?.trades || []).slice().reverse();
    $("trades-sub").textContent = `Showing ${trades.length} most recent causal trades for ${mode === "short_term" ? "Short-Term Tactical Swing" : "Long-Term Cycle (≥365d)"} strategy.`;
    if (!trades.length) {
      $("bt-trades-table").innerHTML = `<p class="panel-sub">No triggered trades in loaded history for this profile.</p>`;
      return;
    }
    let html = `<table><thead><tr><th>Entry Date</th><th class="num-cell">Entry</th><th>Exit Date</th><th class="num-cell">Exit</th><th class="num-cell">Hold</th><th class="num-cell">Net Ret</th><th>Reason</th></tr></thead><tbody>`;
    for (const t of trades) {
      html += `<tr>
        <td class="num">${esc(t.entry_date)}</td>
        <td class="num-cell">${fmtPrice(t.entry_price, r.currency)}</td>
        <td class="num">${esc(t.exit_date)}${t.is_open ? ' <span class="badge bg-warn">OPEN</span>' : ""}</td>
        <td class="num-cell">${fmtPrice(t.exit_price, r.currency)}</td>
        <td class="num-cell">${t.hold_days}d</td>
        <td class="num-cell ${pctClass(t.net_return_pct)}">${fmtPct(t.net_return_pct, 2)}</td>
        <td>${esc(t.exit_reason)}</td>
      </tr>`;
    }
    html += `</tbody></table>`;
    $("bt-trades-table").innerHTML = html;
  }

  function renderAnalogs(r) {
    const entries = [
      ["30-Day Forward Analogs (Short-Term)", r.analogs.short_30d],
      ["365-Day Forward Analogs (Long-Term 1Y)", r.analogs.long_365d],
    ];
    $("analogs-container").innerHTML = entries
      .map(([title, a]) => {
        if (!a || !a.available) {
          return `<div class="analog-box"><strong>${esc(title)}</strong><p class="panel-sub">${esc(a?.reason || "Insufficient history")}</p></div>`;
        }
        const matchRows = (a.matches || [])
          .slice(0, 6)
          .map(
            (m) => `<tr>
            <td class="num">${esc(m.date)}</td>
            <td class="num-cell">${m.similarity_pct.toFixed(0)}%</td>
            <td class="num-cell">${m.rsi_14 ?? "—"}</td>
            <td class="num-cell">${m.mayer_multiple ?? "—"}</td>
            <td class="num-cell ${pctClass(m.forward_return_pct)}">${fmtPct(m.forward_return_pct, 1)}</td>
          </tr>`
          )
          .join("");
        return `
        <div class="analog-box">
          <div style="display:flex;justify-content:space-between;align-items:center">
            <strong>${esc(title)}</strong>
            <span class="badge ${a.positive_rate_pct >= 55 ? "bg-pos" : "bg-warn"}">${a.positive_rate_pct}% Positive (n=${a.sample_count})</span>
          </div>
          <div class="quantile-bar">
            <div class="q-cell"><span>P10</span><strong class="${pctClass(a.p10_pct)}">${fmtPct(a.p10_pct, 1)}</strong></div>
            <div class="q-cell"><span>P25</span><strong class="${pctClass(a.p25_pct)}">${fmtPct(a.p25_pct, 1)}</strong></div>
            <div class="q-cell"><span>Median</span><strong class="${pctClass(a.p50_pct)}">${fmtPct(a.p50_pct, 1)}</strong></div>
            <div class="q-cell"><span>P75</span><strong class="${pctClass(a.p75_pct)}">${fmtPct(a.p75_pct, 1)}</strong></div>
            <div class="q-cell"><span>P90</span><strong class="${pctClass(a.p90_pct)}">${fmtPct(a.p90_pct, 1)}</strong></div>
          </div>
          <div class="table-scroll">
            <table><thead><tr><th>Past Date</th><th class="num-cell">Sim</th><th class="num-cell">RSI</th><th class="num-cell">Mayer</th><th class="num-cell">+${a.horizon_days}d Ret</th></tr></thead><tbody>${matchRows}</tbody></table>
          </div>
        </div>`;
      })
      .join("");
  }

  function renderOracles(r) {
    const blocks = [
      ["Swing Oracle Swings (Hindsight)", r.oracle_benchmarks.short_term || []],
      ["1Y+ Cycle Oracle Swings (Hindsight)", r.oracle_benchmarks.long_term || []],
    ];
    $("oracle-container").innerHTML = blocks
      .map(([title, list]) => {
        if (!list.length) return `<div class="analog-box"><strong>${esc(title)}</strong><p class="panel-sub">None found.</p></div>`;
        const rows = list
          .slice()
          .reverse()
          .map(
            (o) => `<tr>
          <td class="num">${esc(o.entry_date)}</td>
          <td class="num-cell">${fmtPrice(o.entry_price, r.currency)}</td>
          <td class="num">${esc(o.exit_date)}</td>
          <td class="num-cell">${fmtPrice(o.exit_price, r.currency)}</td>
          <td class="num-cell">${o.hold_days}d</td>
          <td class="num-cell pos">${fmtPct(o.return_pct, 1)}</td>
        </tr>`
          )
          .join("");
        return `<div class="analog-box"><strong>${esc(title)}</strong><div class="table-scroll"><table><thead><tr><th>Low Date</th><th class="num-cell">Entry</th><th>High Date</th><th class="num-cell">Exit</th><th class="num-cell">Hold</th><th class="num-cell">Gain</th></tr></thead><tbody>${rows}</tbody></table></div></div>`;
      })
      .join("");
  }

  function renderSentiment(r) {
    const s = r.sentiment;
    const fg = s.fear_greed_current;
    const fgColor = fg === null ? "var(--ink-muted)" : fg <= 25 ? "var(--red)" : fg >= 70 ? "var(--green)" : "var(--amber)";
    $("fng-gauge-box").innerHTML = `
      <div>
        <div class="gauge-score" style="color:${fgColor}">${fg !== null ? fg : "—"}<span style="font-size:16px;color:var(--ink-dim)">/100</span></div>
        <div class="gauge-label" style="color:${fgColor}">${esc(s.fear_greed_label || "Unavailable")}</div>
        <div class="gauge-sub">7d avg: ${s.fear_greed_7d_avg ?? "—"} · 30d avg: ${s.fear_greed_30d_avg ?? "—"} · Historical pct: ${s.fear_greed_percentile !== null ? s.fear_greed_percentile + "%" : "—"}</div>
      </div>
    `;

    const cColor = s.composite_score >= 15 ? "var(--green)" : s.composite_score <= -15 ? "var(--red)" : "var(--amber)";
    const total = Math.max(1, s.bullish_count + s.bearish_count + s.neutral_count);
    $("sent-summary-box").innerHTML = `
      <div class="gauge-box">
        <div>
          <div class="gauge-score" style="color:${cColor}">${s.composite_score >= 0 ? "+" : ""}${s.composite_score.toFixed(1)}</div>
          <div class="gauge-label" style="color:${cColor}">${esc(s.composite_label)}</div>
          <div class="gauge-sub">Fuses 58% Fear &amp; Greed + 42% recency-weighted news polarity (${s.news_sentiment_score >= 0 ? "+" : ""}${s.news_sentiment_score.toFixed(1)})</div>
        </div>
      </div>
      <div class="pillars-list">
        <div>
          <div class="pillar-row-head"><span>Bullish Headlines</span><strong>${s.bullish_count} (${Math.round((s.bullish_count / total) * 100)}%)</strong></div>
          <div class="bar-track"><div class="bar-fill" style="width:${(s.bullish_count / total) * 100}%;background:var(--green)"></div></div>
        </div>
        <div>
          <div class="pillar-row-head"><span>Neutral Headlines</span><strong>${s.neutral_count} (${Math.round((s.neutral_count / total) * 100)}%)</strong></div>
          <div class="bar-track"><div class="bar-fill" style="width:${(s.neutral_count / total) * 100}%;background:var(--accent)"></div></div>
        </div>
        <div>
          <div class="pillar-row-head"><span>Bearish Headlines</span><strong>${s.bearish_count} (${Math.round((s.bearish_count / total) * 100)}%)</strong></div>
          <div class="bar-track"><div class="bar-fill" style="width:${(s.bearish_count / total) * 100}%;background:var(--red)"></div></div>
        </div>
      </div>
    `;

    renderNewsList(r);
  }

  function renderNewsList(r) {
    const filter = state.newsFilter;
    let items = r.sentiment.articles || [];
    if (filter === "coin") items = items.filter((a) => a.scope === "coin");
    else if (filter === "bullish") items = items.filter((a) => a.sentiment_score >= 12);
    else if (filter === "bearish") items = items.filter((a) => a.sentiment_score <= -12);

    if (!items.length) {
      $("news-list").innerHTML = `<p class="panel-sub">No articles match this filter right now.</p>`;
      return;
    }

    $("news-list").innerHTML = items
      .slice(0, 24)
      .map((a) => {
        const cls = a.sentiment_score >= 12 ? "bg-pos" : a.sentiment_score <= -12 ? "bg-neg" : "bg-neu";
        return `
        <article class="news-card">
          <a href="${esc(a.url)}" target="_blank" rel="noopener noreferrer">${esc(a.title)}</a>
          <div class="news-meta">
            <span>${esc(a.source)} · ${a.age_hours < 24 ? `${a.age_hours.toFixed(0)}h ago` : `${(a.age_hours / 24).toFixed(1)}d ago`}</span>
            <span class="badge ${cls}">${esc(a.sentiment_label)} (${a.sentiment_score >= 0 ? "+" : ""}${a.sentiment_score.toFixed(0)})</span>
          </div>
        </article>`;
      })
      .join("");
  }

  function renderGeopolitics(r) {
    const g = r.geopolitics;
    const col = g.risk_index >= 60 ? "var(--red)" : g.risk_index >= 42 ? "var(--amber)" : "var(--green)";
    $("geo-gauge-box").innerHTML = `
      <div>
        <div class="gauge-score" style="color:${col}">${g.risk_index.toFixed(1)}<span style="font-size:16px;color:var(--ink-dim)">/100</span></div>
        <div class="gauge-label"><span class="badge ${riskTierClass(g.risk_tier)}">${esc(g.risk_tier)} VOLATILITY</span></div>
        <div class="gauge-sub">62% Headline Intensity (${g.headline_score.toFixed(1)}) + 38% Macro Market Stress (${g.macro_confirmation_score.toFixed(1)})</div>
      </div>
    `;

    $("geo-pillars").innerHTML = Object.entries(g.category_scores || {})
      .map(([k, val]) => {
        const lbl = (g.category_labels || {})[k] || k;
        const c = val >= 60 ? "var(--red)" : val >= 35 ? "var(--amber)" : "var(--accent)";
        return `
        <div>
          <div class="pillar-row-head"><span>${esc(lbl)}</span><strong style="color:${c}">${val.toFixed(1)}/100</strong></div>
          <div class="bar-track"><div class="bar-fill" style="width:${Math.min(100, val)}%;background:${c}"></div></div>
        </div>`;
      })
      .join("");

    const mLabels = { vix: "VIX Volatility", oil: "Crude Oil (WTI)", gold: "Gold Futures", dxy: "US Dollar (DXY)", sp500: "S&P 500" };
    $("macro-grid").innerHTML = Object.entries(g.macro_indicators || {})
      .map(([k, info]) => {
        const chg = info.change_30d_pct;
        const stressUp = (k === "vix" || k === "oil" || k === "dxy") && chg > 5;
        return `
        <div class="macro-card">
          <div class="mc-name">${esc(mLabels[k] || k)}</div>
          <div class="mc-val">${Number(info.value).toLocaleString("en-US", { maximumFractionDigits: 2 })}</div>
          <div class="mc-chg ${stressUp ? "neg" : pctClass(chg)}">30d: ${fmtPct(chg, 1)}</div>
        </div>`;
      })
      .join("");

    $("geo-signals-box").innerHTML = (g.active_signals || []).length
      ? g.active_signals.map((s) => `<div class="signal-item">${esc(s)}</div>`).join("")
      : `<div class="panel-sub" style="margin-top:10px">No acute macro/geopolitical shock thresholds triggered currently.</div>`;

    const shocks = g.historical_shocks || [];
    if (shocks.length) {
      let html = `<table><thead><tr><th>Date</th><th>Global Shock Event</th><th>Category</th><th class="num-cell">+7d</th><th class="num-cell">+30d</th><th class="num-cell">+90d</th><th class="num-cell">Max 30d DD</th></tr></thead><tbody>`;
      for (const sh of shocks) {
        html += `<tr>
          <td class="num">${esc(sh.date)}</td>
          <td><strong>${esc(sh.event)}</strong></td>
          <td style="color:var(--ink-muted)">${esc(sh.category)}</td>
          <td class="num-cell ${pctClass(sh.ret_7d_pct)}">${fmtPct(sh.ret_7d_pct, 1)}</td>
          <td class="num-cell ${pctClass(sh.ret_30d_pct)}">${fmtPct(sh.ret_30d_pct, 1)}</td>
          <td class="num-cell ${pctClass(sh.ret_90d_pct)}">${fmtPct(sh.ret_90d_pct, 1)}</td>
          <td class="num-cell neg">${fmtPct(sh.max_dd_30d_pct, 1)}</td>
        </tr>`;
      }
      html += `</tbody></table>`;
      $("shock-table").innerHTML = html;
    } else {
      $("shock-table").innerHTML = `<p class="panel-sub">Asset history does not span the listed historical shock dates.</p>`;
    }

    const rs = g.regime_stats || {};
    const pills = [];
    if (rs.high_vix_30d_avg_pct !== undefined) {
      pills.push(`Avg +30d when VIX ≥ 25: <strong class="${pctClass(rs.high_vix_30d_avg_pct)}">${fmtPct(rs.high_vix_30d_avg_pct, 1)}</strong> (${rs.high_vix_days_observed}d)`);
    }
    if (rs.calm_vix_30d_avg_pct !== undefined) {
      pills.push(`Avg +30d when VIX &lt; 18: <strong class="${pctClass(rs.calm_vix_30d_avg_pct)}">${fmtPct(rs.calm_vix_30d_avg_pct, 1)}</strong>`);
    }
    if (rs.oil_spike_30d_avg_pct !== undefined) {
      pills.push(`Avg +30d during Oil ≥+12%/30d spikes: <strong class="${pctClass(rs.oil_spike_30d_avg_pct)}">${fmtPct(rs.oil_spike_30d_avg_pct, 1)}</strong> (${rs.oil_spike_days_observed}d)`);
    }
    $("regime-stats-strip").innerHTML = pills.map((p) => `<div class="regime-pill">${p}</div>`).join("");

    const evs = g.top_events || [];
    $("geo-news-list").innerHTML = evs.length
      ? evs
          .slice(0, 18)
          .map((e) => {
            const tags = (e.geo_categories || []).map((c) => (g.category_labels[c] || c).split(" ")[0]).join(" · ");
            const sevCls = e.geo_severity >= 5 ? "bg-neg" : e.geo_severity >= 2.5 ? "bg-warn" : "bg-neu";
            return `
            <article class="news-card">
              <a href="${esc(e.url)}" target="_blank" rel="noopener noreferrer">${esc(e.title)}</a>
              <div class="news-meta">
                <span>${esc(e.source)} · ${esc(tags)} · ${e.age_hours.toFixed(0)}h ago</span>
                <span class="badge ${sevCls}">Sev ${e.geo_severity.toFixed(1)}/10</span>
              </div>
            </article>`;
          })
          .join("")
      : `<p class="panel-sub">No severe geopolitical headlines matched right now.</p>`;
  }

  function renderFooter(r) {
    $("sources-row").innerHTML = (r.sources || [])
      .map((s) => {
        const dot = s.status === "LIVE" ? "var(--green)" : s.status === "CACHED" ? "var(--accent)" : s.status === "FALLBACK" ? "var(--amber)" : "var(--red)";
        return `<span class="src-chip" title="${esc(s.detail)}"><span style="color:${dot}">●</span> ${esc(s.name)}: ${esc(s.status)} (${s.record_count})</span>`;
      })
      .join("");
    $("disclaimer-text").textContent = r.disclaimer || "";
  }

  // =========================================================================
  // HiDPI Interactive Canvas Charts (Zero external CDN dependency!)
  // =========================================================================
  function setupCanvas(canvas) {
    const rect = canvas.parentElement.getBoundingClientRect();
    const dpr = window.devicePixelRatio || 1;
    const w = Math.max(200, Math.floor(rect.width));
    const h = Math.max(120, Math.floor(rect.height));
    canvas.width = w * dpr;
    canvas.height = h * dpr;
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return { ctx, w, h };
  }

  function getFilteredSeries() {
    const all = state.report?.chart_series || [];
    if (!state.rangeDays || all.length <= 2) return all;
    const lastDate = new Date(all[all.length - 1].date + "T00:00:00Z");
    const cutoff = new Date(lastDate.getTime() - state.rangeDays * 86400000);
    const isoCut = cutoff.toISOString().slice(0, 10);
    const sliced = all.filter((p) => p.date >= isoCut);
    return sliced.length >= 10 ? sliced : all;
  }

  let priceChartMeta = null;

  function drawPriceChart(hoverIdx = -1) {
    const canvas = $("price-chart");
    if (!canvas || !state.report) return;
    const data = getFilteredSeries();
    if (data.length < 2) return;

    const { ctx, w, h } = setupCanvas(canvas);
    const pad = { l: 72, r: 28, t: 18, b: 28 };
    const pw = w - pad.l - pad.r;
    const ph = h - pad.t - pad.b;

    const yTrans = (v) => (state.logScale ? Math.log10(Math.max(v, 1e-6)) : v);
    const vals = [];
    for (const p of data) {
      vals.push(yTrans(p.close));
      if (state.showSma && p.sma_50) vals.push(yTrans(p.sma_50));
      if (state.showSma && p.sma_200) vals.push(yTrans(p.sma_200));
    }
    let yMin = Math.min(...vals);
    let yMax = Math.max(...vals);
    const span = yMax - yMin || 1;
    yMin -= span * 0.05;
    if (!state.logScale) yMin = Math.max(0, yMin);
    yMax += span * 0.08;

    const xOf = (i) => pad.l + (i / (data.length - 1)) * pw;
    const yOf = (raw) => pad.t + ph - ((yTrans(raw) - yMin) / (yMax - yMin)) * ph;

    // Grid lines
    ctx.strokeStyle = "rgba(255,255,255,0.06)";
    ctx.lineWidth = 1;
    ctx.font = "10px ui-monospace, monospace";
    ctx.fillStyle = "#66788e";
    ctx.textAlign = "right";
    for (let g = 0; g <= 4; g++) {
      const y = pad.t + (g / 4) * ph;
      const tv = yMax - (g / 4) * (yMax - yMin);
      const disp = state.logScale ? Math.pow(10, tv) : Math.max(0, tv);
      ctx.beginPath();
      ctx.moveTo(pad.l, y);
      ctx.lineTo(w - pad.r, y);
      ctx.stroke();
      const shortPx =
        disp >= 1000000 ? `${(disp / 1000000).toFixed(1)}M`
        : disp >= 1000 ? `${(disp / 1000).toFixed(disp >= 100000 ? 0 : 1)}k`
        : disp >= 1 ? disp.toFixed(0)
        : disp.toFixed(4);
      ctx.fillText((CCY_SYM[state.currency] || "") + shortPx, pad.l - 8, y + 3);
    }

    // X-axis labels (align edges inward so dates never clip)
    const xTicks = Math.min(6, data.length);
    for (let k = 0; k < xTicks; k++) {
      const i = Math.round((k / Math.max(1, xTicks - 1)) * (data.length - 1));
      ctx.textAlign = k === 0 ? "left" : k === xTicks - 1 ? "right" : "center";
      ctx.fillText(data[i].date.slice(0, 7), xOf(i), h - 8);
    }

    // Geopolitical historical shock lines
    if (state.showShocks) {
      const shocks = state.report.geopolitics?.historical_shocks || [];
      ctx.save();
      ctx.setLineDash([3, 3]);
      ctx.strokeStyle = "rgba(244,63,94,0.38)";
      ctx.fillStyle = "rgba(253,164,175,0.72)";
      ctx.font = "9px ui-monospace, monospace";
      ctx.textAlign = "left";
      for (const sh of shocks) {
        if (sh.date < data[0].date || sh.date > data[data.length - 1].date) continue;
        const idx = data.findIndex((p) => p.date >= sh.date);
        if (idx >= 0) {
          const x = xOf(idx);
          ctx.beginPath();
          ctx.moveTo(x, pad.t);
          ctx.lineTo(x, pad.t + ph);
          ctx.stroke();
        }
      }
      ctx.restore();
    }

    // Area fill under price
    ctx.beginPath();
    data.forEach((p, i) => {
      const x = xOf(i);
      const y = yOf(p.close);
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.lineTo(xOf(data.length - 1), pad.t + ph);
    ctx.lineTo(xOf(0), pad.t + ph);
    ctx.closePath();
    const grad = ctx.createLinearGradient(0, pad.t, 0, pad.t + ph);
    grad.addColorStop(0, "rgba(56,189,248,0.18)");
    grad.addColorStop(1, "rgba(56,189,248,0.0)");
    ctx.fillStyle = grad;
    ctx.fill();

    // Helper line drawer
    const drawSeries = (key, color, width = 1.4) => {
      ctx.beginPath();
      ctx.strokeStyle = color;
      ctx.lineWidth = width;
      let started = false;
      data.forEach((p, i) => {
        const v = p[key];
        if (v === null || v === undefined) {
          started = false;
          return;
        }
        const x = xOf(i);
        const y = yOf(v);
        if (!started) {
          ctx.moveTo(x, y);
          started = true;
        } else {
          ctx.lineTo(x, y);
        }
      });
      ctx.stroke();
    };

    if (state.showSma) {
      drawSeries("sma_200", "rgba(226,232,240,0.68)", 1.3);
      drawSeries("sma_50", "rgba(245,158,11,0.8)", 1.2);
    }
    drawSeries("close", "#38bdf8", 2.0);

    // Backtest entry/exit markers (long-term + short-term recent)
    if (state.showTrades) {
      const trades = [
        ...(state.report.backtests.long_term?.trades || []),
        ...(state.report.backtests.short_term?.trades || []).slice(-10),
      ];
      for (const tr of trades) {
        if (tr.entry_date >= data[0].date) {
          const ei = data.findIndex((p) => p.date >= tr.entry_date);
          if (ei >= 0) {
            const x = xOf(ei);
            const y = yOf(data[ei].close);
            ctx.fillStyle = "#10b981";
            ctx.beginPath();
            ctx.moveTo(x, y + 6);
            ctx.lineTo(x - 4, y + 13);
            ctx.lineTo(x + 4, y + 13);
            ctx.closePath();
            ctx.fill();
          }
        }
        if (!tr.is_open && tr.exit_date >= data[0].date) {
          const xi = data.findIndex((p) => p.date >= tr.exit_date);
          if (xi >= 0) {
            const x = xOf(xi);
            const y = yOf(data[xi].close);
            ctx.fillStyle = "#f43f5e";
            ctx.beginPath();
            ctx.moveTo(x, y - 6);
            ctx.lineTo(x - 4, y - 13);
            ctx.lineTo(x + 4, y - 13);
            ctx.closePath();
            ctx.fill();
          }
        }
      }
    }

    // Hover crosshair
    if (hoverIdx >= 0 && hoverIdx < data.length) {
      const hx = xOf(hoverIdx);
      const hy = yOf(data[hoverIdx].close);
      ctx.strokeStyle = "rgba(255,255,255,0.28)";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(hx, pad.t);
      ctx.lineTo(hx, pad.t + ph);
      ctx.stroke();
      ctx.fillStyle = "#38bdf8";
      ctx.beginPath();
      ctx.arc(hx, hy, 4, 0, Math.PI * 2);
      ctx.fill();
    }

    priceChartMeta = { data, pad, pw, w, h };
  }

  let eqChartMeta = null;

  function drawEquityChart(hoverIdx = -1) {
    const canvas = $("equity-chart");
    if (!canvas || !state.report) return;
    const curve = state.report.backtests[state.btMode]?.equity_curve || [];
    if (curve.length < 2) return;

    const { ctx, w, h } = setupCanvas(canvas);
    const pad = { l: 64, r: 28, t: 16, b: 26 };
    const pw = w - pad.l - pad.r;
    const ph = h - pad.t - pad.b;

    const vals = [];
    for (const p of curve) {
      vals.push(Math.log10(Math.max(p.strategy, 1)));
      vals.push(Math.log10(Math.max(p.buy_hold, 1)));
    }
    const yMin = Math.min(...vals) - 0.08;
    const yMax = Math.max(...vals) + 0.08;
    const xOf = (i) => pad.l + (i / (curve.length - 1)) * pw;
    const yOf = (v) => pad.t + ph - ((Math.log10(Math.max(v, 1)) - yMin) / (yMax - yMin || 1)) * ph;

    ctx.strokeStyle = "rgba(255,255,255,0.06)";
    ctx.font = "10px ui-monospace, monospace";
    ctx.fillStyle = "#66788e";
    ctx.textAlign = "right";
    for (let g = 0; g <= 4; g++) {
      const y = pad.t + (g / 4) * ph;
      const val = Math.pow(10, yMax - (g / 4) * (yMax - yMin));
      ctx.beginPath();
      ctx.moveTo(pad.l, y);
      ctx.lineTo(w - pad.r, y);
      ctx.stroke();
      ctx.fillText(val >= 1000 ? `${(val / 1000).toFixed(1)}k` : val.toFixed(0), pad.l - 8, y + 3);
    }

    for (let k = 0; k < 5; k++) {
      const i = Math.round((k / 4) * (curve.length - 1));
      ctx.textAlign = k === 0 ? "left" : k === 4 ? "right" : "center";
      ctx.fillText(curve[i].date.slice(0, 7), xOf(i), h - 8);
    }

    const line = (key, color, lw) => {
      ctx.beginPath();
      ctx.strokeStyle = color;
      ctx.lineWidth = lw;
      curve.forEach((p, i) => {
        if (i === 0) ctx.moveTo(xOf(i), yOf(p[key]));
        else ctx.lineTo(xOf(i), yOf(p[key]));
      });
      ctx.stroke();
    };
    line("buy_hold", "rgba(148,163,184,0.65)", 1.5);
    line("strategy", "#10b981", 2.2);

    ctx.font = "11px ui-sans-serif, sans-serif";
    ctx.textAlign = "left";
    ctx.fillStyle = "#10b981";
    ctx.fillText("● Causal Strategy (net of fees)", pad.l + 10, pad.t + 14);
    ctx.fillStyle = "#94a3b8";
    ctx.fillText("● Buy & Hold", pad.l + 210, pad.t + 14);

    if (hoverIdx >= 0 && hoverIdx < curve.length) {
      const x = xOf(hoverIdx);
      ctx.strokeStyle = "rgba(255,255,255,0.28)";
      ctx.beginPath();
      ctx.moveTo(x, pad.t);
      ctx.lineTo(x, pad.t + ph);
      ctx.stroke();
    }
    eqChartMeta = { curve, pad, pw, w, h };
  }

  function drawFngChart() {
    const canvas = $("fng-chart");
    if (!canvas || !state.report) return;
    const hist = state.report.sentiment.fng_history || [];
    if (hist.length < 2) return;
    const { ctx, w, h } = setupCanvas(canvas);
    const pad = { l: 30, r: 8, t: 10, b: 20 };
    const pw = w - pad.l - pad.r;
    const ph = h - pad.t - pad.b;
    const xOf = (i) => pad.l + (i / (hist.length - 1)) * pw;
    const yOf = (v) => pad.t + ph - (v / 100) * ph;

    // 25 / 50 / 75 bands
    [25, 50, 75].forEach((lvl) => {
      const y = yOf(lvl);
      ctx.strokeStyle = lvl === 25 ? "rgba(244,63,94,0.25)" : lvl === 75 ? "rgba(16,185,129,0.25)" : "rgba(255,255,255,0.08)";
      ctx.beginPath();
      ctx.moveTo(pad.l, y);
      ctx.lineTo(w - pad.r, y);
      ctx.stroke();
      ctx.fillStyle = "#66788e";
      ctx.font = "9px ui-monospace, monospace";
      ctx.textAlign = "right";
      ctx.fillText(String(lvl), pad.l - 5, y + 3);
    });

    ctx.beginPath();
    ctx.strokeStyle = "#f59e0b";
    ctx.lineWidth = 1.6;
    hist.forEach((p, i) => {
      if (i === 0) ctx.moveTo(xOf(i), yOf(p.value));
      else ctx.lineTo(xOf(i), yOf(p.value));
    });
    ctx.stroke();
  }

  // Hover tooltip wiring
  $("price-chart").addEventListener("mousemove", (e) => {
    if (!priceChartMeta) return;
    const { data, pad, pw } = priceChartMeta;
    const rect = e.target.getBoundingClientRect();
    const x = e.clientX - rect.left;
    const frac = Math.max(0, Math.min(1, (x - pad.l) / pw));
    const idx = Math.round(frac * (data.length - 1));
    const p = data[idx];
    drawPriceChart(idx);
    const tip = $("price-tooltip");
    tip.classList.remove("hidden");
    const nearbyShock = (state.report.geopolitics?.historical_shocks || []).find(
      (sh) => Math.abs(new Date(sh.date) - new Date(p.date)) < 14 * 86400000
    );
    tip.innerHTML = `
      <div><strong>${p.date}</strong></div>
      <div>Price: ${fmtPrice(p.close)}</div>
      ${p.sma_50 ? `<div>SMA50: ${fmtPrice(p.sma_50)}</div>` : ""}
      ${p.sma_200 ? `<div>SMA200: ${fmtPrice(p.sma_200)}</div>` : ""}
      <div>RSI: ${p.rsi_14 ?? "—"} · Mayer: ${p.mayer ?? "—"}×</div>
      <div>F&amp;G: ${p.fng ?? "—"} · S/L Score: ${p.short_score}/${p.long_score}</div>
      ${nearbyShock ? `<div style="color:#fda4af">⚠ ${esc(nearbyShock.event)}</div>` : ""}
    `;
    const left = x > rect.width * 0.62 ? x - 210 : x + 16;
    tip.style.left = `${Math.max(8, left)}px`;
    tip.style.top = "14px";
  });
  $("price-chart").addEventListener("mouseleave", () => {
    $("price-tooltip").classList.add("hidden");
    drawPriceChart(-1);
  });

  $("equity-chart").addEventListener("mousemove", (e) => {
    if (!eqChartMeta) return;
    const { curve, pad, pw } = eqChartMeta;
    const rect = e.target.getBoundingClientRect();
    const x = e.clientX - rect.left;
    const frac = Math.max(0, Math.min(1, (x - pad.l) / pw));
    const idx = Math.round(frac * (curve.length - 1));
    const p = curve[idx];
    drawEquityChart(idx);
    const tip = $("equity-tooltip");
    tip.classList.remove("hidden");
    tip.innerHTML = `<div><strong>${p.date}</strong></div><div class="pos">Strategy: ${p.strategy.toFixed(1)}</div><div style="color:#94a3b8">Buy &amp; Hold: ${p.buy_hold.toFixed(1)}</div>`;
    tip.style.left = `${Math.max(8, x > rect.width * 0.65 ? x - 170 : x + 14)}px`;
    tip.style.top = "14px";
  });
  $("equity-chart").addEventListener("mouseleave", () => {
    $("equity-tooltip").classList.add("hidden");
    drawEquityChart(-1);
  });

  // UI Event Wiring
  $("search-form").addEventListener("submit", (e) => {
    e.preventDefault();
    $("search-dropdown").classList.add("hidden");
    loadAnalysis($("symbol-input").value, false);
  });

  $("refresh-btn").addEventListener("click", () => loadAnalysis(state.symbol, true));
  $("currency-select").addEventListener("change", (e) => {
    state.currency = e.target.value;
    loadAnalysis(state.symbol, false);
  });

  document.querySelectorAll(".coin-chip").forEach((btn) => {
    btn.addEventListener("click", () => loadAnalysis(btn.dataset.symbol, false));
  });

  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab-btn").forEach((b) => {
        b.classList.toggle("active", b === btn);
        b.setAttribute("aria-selected", b === btn ? "true" : "false");
      });
      document.querySelectorAll(".tab-pane").forEach((p) => {
        p.classList.toggle("active", p.id === `tab-${btn.dataset.tab}`);
      });
      requestAnimationFrame(() => {
        drawPriceChart();
        drawEquityChart();
        drawFngChart();
      });
    });
  });

  document.querySelectorAll("#range-group button").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.rangeDays = Number(btn.dataset.range);
      document.querySelectorAll("#range-group button").forEach((b) => b.classList.toggle("active", b === btn));
      drawPriceChart();
    });
  });

  ["toggle-sma", "toggle-trades", "toggle-shocks", "toggle-log"].forEach((id) => {
    $(id).addEventListener("change", () => {
      state.showSma = $("toggle-sma").checked;
      state.showTrades = $("toggle-trades").checked;
      state.showShocks = $("toggle-shocks").checked;
      state.logScale = $("toggle-log").checked;
      drawPriceChart();
    });
  });

  document.querySelectorAll("#bt-mode-group button").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.btMode = btn.dataset.bt;
      document.querySelectorAll("#bt-mode-group button").forEach((b) => b.classList.toggle("active", b === btn));
      drawEquityChart();
      if (state.report) renderTradesTable(state.report);
    });
  });

  document.querySelectorAll("#news-filter-group button").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.newsFilter = btn.dataset.filter;
      document.querySelectorAll("#news-filter-group button").forEach((b) => b.classList.toggle("active", b === btn));
      if (state.report) renderNewsList(state.report);
    });
  });

  // Live coin search dropdown
  $("symbol-input").addEventListener("input", () => {
    clearTimeout(state.searchTimer);
    const q = $("symbol-input").value.trim();
    const dd = $("search-dropdown");
    if (!q) {
      dd.classList.add("hidden");
      return;
    }
    state.searchTimer = setTimeout(async () => {
      try {
        const res = await fetch(`/api/search?q=${encodeURIComponent(q)}`);
        const data = await res.json();
        const items = data.results || [];
        if (!items.length) {
          dd.classList.add("hidden");
          return;
        }
        dd.innerHTML = items
          .slice(0, 8)
          .map((c) => `<div class="search-item" data-sym="${esc(c.symbol)}"><strong>${esc(c.symbol)}</strong><span>${esc(c.name)}</span></div>`)
          .join("");
        dd.querySelectorAll(".search-item").forEach((el) => {
          el.addEventListener("click", () => {
            dd.classList.add("hidden");
            loadAnalysis(el.dataset.sym, false);
          });
        });
        dd.classList.remove("hidden");
      } catch {
        dd.classList.add("hidden");
      }
    }, 240);
  });

  document.addEventListener("click", (e) => {
    if (!e.target.closest(".search-wrap")) {
      $("search-dropdown").classList.add("hidden");
    }
  });

  window.addEventListener("resize", () => {
    if (state.report) {
      drawPriceChart();
      drawEquityChart();
      drawFngChart();
    }
  });

  // Initial load
  loadAnalysis("BTC", false);
})();
