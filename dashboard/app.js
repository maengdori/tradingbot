let data = window.__PAPER_TRADING_STATE__ || {
  portfolio: { candidate_rankings: [], open_positions: [], closed_trades: [] },
  analytics: {},
  decision_analytics: {},
  exposures: {},
  chart_context: {},
  events: [],
  decisions: [],
  trade_history: [],
  autopilot: {},
};

let chartContext = data.chart_context || {};
let selectedSymbol =
  chartContext.default_symbol ||
  data.portfolio.open_positions?.[0]?.symbol ||
  data.portfolio.candidate_rankings?.[0]?.symbol ||
  "BTCUSDT";
let currentQuotes = {};
let lastChartSignature = "";
let liveQuoteIntervalId = null;
let uiRefreshIntervalId = null;
let activeBottomView = "history";
let manualClosePending = {};
let modeSwitchPending = "";
let modeSwitchRequestedAt = 0;
let lastDashboardRefreshAt = Date.now();
let lastSessionId = "";
let dashboardRefreshInFlight = false;
const DESKTOP_TIMEZONE = "Asia/Seoul";
const DESKTOP_LOCALE = "ko-KR";

const money = (value) =>
  new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: 2,
  }).format(value || 0);

const signedPercentText = (value, digits = 2) => {
  const numeric = Number(value);
  if (!Number.isFinite(numeric)) return "-";
  const sign = numeric > 0 ? "+" : "";
  return `${sign}${numeric.toFixed(digits)}%`;
};

const metricText = (value) => {
  if (value === null || value === undefined) return "-";
  const numeric = Number(value);
  if (!Number.isFinite(numeric)) return "-";
  return numeric.toLocaleString("en-US", {
    minimumFractionDigits: 0,
    maximumFractionDigits: 2,
  });
};

const setText = (id, value, className = "") => {
  const el = document.getElementById(id);
  if (!el) return;
  el.textContent = value;
  el.className = className;
};

const resolveDisplayDigits = (numeric, digits = 4) => {
  const abs = Math.abs(Number(numeric));
  if (!Number.isFinite(abs)) return digits;
  if (abs === 0) return digits;
  if (abs < 0.0001) return Math.max(digits, 8);
  if (abs < 0.001) return Math.max(digits, 7);
  if (abs < 0.01) return Math.max(digits, 6);
  if (abs < 0.1) return Math.max(digits, 5);
  return digits;
};

const numberText = (value, digits = 4) => {
  const numeric = Number(value);
  if (!Number.isFinite(numeric)) return "-";
  const resolvedDigits = resolveDisplayDigits(numeric, digits);
  const abs = Math.abs(numeric);
  let minimumFractionDigits = 0;
  if (abs >= 1) {
    minimumFractionDigits = digits > 2 ? 2 : digits;
  } else if (abs >= 0.1) {
    minimumFractionDigits = Math.min(resolvedDigits, 4);
  } else if (abs >= 0.01) {
    minimumFractionDigits = Math.min(resolvedDigits, 4);
  } else if (abs >= 0.001) {
    minimumFractionDigits = Math.min(resolvedDigits, 5);
  } else if (abs >= 0.0001) {
    minimumFractionDigits = Math.min(resolvedDigits, 6);
  } else {
    minimumFractionDigits = resolvedDigits;
  }
  return numeric.toLocaleString("en-US", {
    minimumFractionDigits,
    maximumFractionDigits: resolvedDigits,
  });
};

const percentText = (value) => {
  const numeric = Number(value);
  if (!Number.isFinite(numeric)) return "-";
  return `${(numeric * 100).toFixed(2)}%`;
};

const normalizeTimestamp = (value, assumeUtcNaive = false) => {
  if (!value) return null;
  const text = String(value).trim();
  if (!text) return null;
  const hasTimezone = /(?:Z|[+-]\d{2}:\d{2})$/i.test(text);
  const normalized = assumeUtcNaive && !hasTimezone ? `${text}Z` : text;
  const parsed = new Date(normalized);
  if (Number.isNaN(parsed.getTime())) return null;
  return parsed;
};

const dateTimeText = (value, assumeUtcNaive = false) => {
  if (!value) return "-";
  const parsed = normalizeTimestamp(value, assumeUtcNaive);
  if (!parsed) return String(value);
  return parsed.toLocaleString(DESKTOP_LOCALE, {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
    timeZone: DESKTOP_TIMEZONE,
  });
};

const relativeTimeText = (value, assumeUtcNaive = false) => {
  if (!value) return "-";
  const parsed = normalizeTimestamp(value, assumeUtcNaive);
  if (!parsed) return "-";
  const diffSec = Math.max(0, Math.floor((Date.now() - parsed.getTime()) / 1000));
  if (diffSec < 10) return "방금 전";
  if (diffSec < 60) return `${diffSec}초 전`;
  const diffMin = Math.floor(diffSec / 60);
  if (diffMin < 60) return `${diffMin}분 전`;
  const diffHour = Math.floor(diffMin / 60);
  if (diffHour < 24) return `${diffHour}시간 전`;
  const diffDay = Math.floor(diffHour / 24);
  return `${diffDay}일 전`;
};

const durationText = (startValue, endValue = Date.now(), assumeUtcNaive = false) => {
  if (!startValue) return "-";
  const startedAt = normalizeTimestamp(startValue, assumeUtcNaive);
  if (!startedAt) return "-";

  let endMs = Date.now();
  if (typeof endValue === "number") {
    endMs = endValue;
  } else {
    const endedAt = normalizeTimestamp(endValue, assumeUtcNaive);
    if (!endedAt) return "-";
    endMs = endedAt.getTime();
  }

  const diffSec = Math.max(0, Math.floor((endMs - startedAt.getTime()) / 1000));
  if (diffSec < 60) return `${diffSec}초`;
  const minutes = Math.floor(diffSec / 60);
  const seconds = diffSec % 60;
  if (minutes < 60) return seconds ? `${minutes}분 ${seconds}초` : `${minutes}분`;
  const hours = Math.floor(minutes / 60);
  const remainMinutes = minutes % 60;
  if (hours < 24) return remainMinutes ? `${hours}시간 ${remainMinutes}분` : `${hours}시간`;
  const days = Math.floor(hours / 24);
  const remainHours = hours % 24;
  return remainHours ? `${days}일 ${remainHours}시간` : `${days}일`;
};

const safeArray = (value) => (Array.isArray(value) ? value : []);

const tagBadges = (items, tone = "") =>
  safeArray(items)
    .filter(Boolean)
    .map((item) => `<span class="badge ${tone}">${item}</span>`)
    .join("");

const normalizeReasonTag = (reason) => {
  if (!reason) return "";
  const raw = String(reason).trim();
  if (!raw) return "";
  if (raw.includes("=")) {
    const [key, value] = raw.split("=");
    const shortKeyMap = {
      regime: "regime",
      bias: "bias",
      entry_type: "setup",
      price_vs_ema20: "ema20",
      volume_ratio: "vol",
      atr_ratio: "atr",
    };
    const label = shortKeyMap[key] || key;
    return `${label}:${value}`;
  }
  return raw.replaceAll("_", " ");
};

const reasonTags = (reasons, limit = 3, tone = "") =>
  safeArray(reasons)
    .map(normalizeReasonTag)
    .filter(Boolean)
    .slice(0, limit);

const modeProfileMeta = (mode) =>
  mode === "scalping"
    ? {
        label: "스켈핑모드",
        summary: "1분봉 초단타. 수분 내 반복 진입/청산으로 작은 수익을 빠르게 누적합니다.",
        bullets: ["1분봉", "짧은 TP/SL", "빠른 시간청산", "더 잦은 진입"],
      }
    : {
        label: "단타모드",
        summary: "5분봉 중심. 신호 수는 적지만 더 구조적인 추세와 눌림목을 노립니다.",
        bullets: ["5분봉", "넓은 TP", "더 긴 보유", "보수적 필터"],
      };

const liveContextRegime = (position) =>
  position?.latest_context?.regime || position?.market_state || "-";

const normalizePrice = (value) => {
  const numeric = Number(value);
  return Number.isFinite(numeric) && numeric > 0 ? numeric : null;
};

const resolveEnginePrice = (symbol, position = null) =>
  normalizePrice(chartContext.latest_prices?.[symbol]) ||
  normalizePrice(position?.latest_context?.close) ||
  normalizePrice(position?.latest_context?.entry_price) ||
  normalizePrice(position?.average_entry_price) ||
  normalizePrice(position?.entry_price);

const resolveLivePrice = (symbol, position = null) => {
  const quotePrice = normalizePrice(currentQuotes[symbol]?.lastPrice);
  const enginePrice = resolveEnginePrice(symbol, position);
  if (quotePrice && enginePrice) {
    const ratio = quotePrice / enginePrice;
    if (ratio < 0.2 || ratio > 5) {
      return enginePrice;
    }
  }
  return quotePrice || enginePrice;
};

const quoteAgeText = (symbol) => {
  const updatedAt = currentQuotes[symbol]?.updatedAt;
  if (!updatedAt) return "-";
  const diffSec = Math.max(0, Math.floor((Date.now() - updatedAt) / 1000));
  return diffSec <= 1 ? "방금" : `${diffSec}초 전`;
};

const renderOfflineMiniChart = (container) => {
  const candles = safeArray(chartContext.recent_candles?.[selectedSymbol]);
  if (!candles.length) {
    return false;
  }
  const width = 960;
  const height = 430;
  const padX = 14;
  const padY = 18;
  const plotWidth = width - padX * 2;
  const plotHeight = height - padY * 2;
  const highs = candles.map((item) => Number(item.high));
  const lows = candles.map((item) => Number(item.low));
  const min = Math.min(...lows);
  const max = Math.max(...highs);
  const range = max - min || Math.max(max * 0.01, 1);
  const candleWidth = Math.max(3, Math.floor(plotWidth / candles.length) - 1);
  const xStep = plotWidth / Math.max(candles.length, 1);
  const y = (price) => padY + ((max - price) / range) * plotHeight;
  const x = (index) => padX + index * xStep + xStep / 2;

  const candlesSvg = candles
    .map((candle, index) => {
      const open = Number(candle.open);
      const high = Number(candle.high);
      const low = Number(candle.low);
      const close = Number(candle.close);
      const up = close >= open;
      const color = up ? "#29d391" : "#ff6b7a";
      const wickX = x(index);
      const bodyTop = y(Math.max(open, close));
      const bodyBottom = y(Math.min(open, close));
      const bodyHeight = Math.max(2, bodyBottom - bodyTop);
      const bodyX = wickX - candleWidth / 2;
      return `
        <line x1="${wickX.toFixed(2)}" y1="${y(high).toFixed(2)}" x2="${wickX.toFixed(2)}" y2="${y(low).toFixed(2)}" stroke="${color}" stroke-width="1.2" />
        <rect x="${bodyX.toFixed(2)}" y="${bodyTop.toFixed(2)}" width="${candleWidth}" height="${bodyHeight.toFixed(2)}" rx="1.5" fill="${color}" />
      `;
    })
    .join("");

  const latest = candles[candles.length - 1];
  const earliest = candles[0];
  container.innerHTML = `
    <div class="sim-chart-shell">
      <svg class="sim-chart-svg" viewBox="0 0 ${width} ${height}" preserveAspectRatio="none" aria-label="offline chart">
        <rect x="0" y="0" width="${width}" height="${height}" fill="rgba(10,18,31,0.92)" />
        ${[0.2, 0.4, 0.6, 0.8].map((ratio) => {
          const lineY = padY + plotHeight * ratio;
          return `<line x1="${padX}" y1="${lineY.toFixed(2)}" x2="${width - padX}" y2="${lineY.toFixed(2)}" stroke="rgba(255,255,255,0.06)" stroke-width="1" />`;
        }).join("")}
        ${candlesSvg}
      </svg>
      <div class="sim-chart-meta">
        <div class="stat-box"><div class="muted">Simulated Feed</div><strong>${selectedSymbol}</strong></div>
        <div class="stat-box"><div class="muted">Timeframe</div><strong>${chartContext.timeframe || "5"}m</strong></div>
        <div class="stat-box"><div class="muted">Latest Sim Price</div><strong>${numberText(Number(latest.close), 4)}</strong></div>
        <div class="stat-box"><div class="muted">Window</div><strong>${dateTimeText(earliest.timestamp, true)} -> ${dateTimeText(latest.timestamp, true)}</strong></div>
      </div>
    </div>
  `;
  return true;
};

const renderExternalChart = (container, tvSymbol) => {
  if (!window.TradingView || !window.TradingView.widget) {
    container.textContent = `TradingView script unavailable. Selected: ${tvSymbol}`;
    return;
  }
  new window.TradingView.widget({
    autosize: true,
    symbol: tvSymbol,
    interval: String(chartContext.timeframe || "5"),
    timezone: DESKTOP_TIMEZONE,
    theme: "dark",
    style: "1",
    locale: "ko",
    enable_publishing: false,
    allow_symbol_change: false,
    hide_legend: false,
    withdateranges: true,
    container_id: "tvChart",
  });
};

const renderChartFallbackState = (container) => {
  const stale = isHeartbeatStale();
  const message = stale
    ? `엔진 반영이 지연 중입니다. 마지막 상태는 ${payloadAgeSec()}초 전 데이터입니다.`
    : "현재 세션에는 렌더 가능한 로컬 캔들이 아직 없습니다.";
  container.innerHTML = `
    <div class="sim-chart-shell chart-fallback">
      <div class="sim-chart-meta chart-fallback-meta">
        <div class="stat-box"><div class="muted">Selected</div><strong>${selectedSymbol}</strong></div>
        <div class="stat-box"><div class="muted">Mode</div><strong>${chartContext.trading_mode_label || "-"}</strong></div>
        <div class="stat-box"><div class="muted">Timeframe</div><strong>${chartContext.timeframe || "-"}m</strong></div>
        <div class="stat-box"><div class="muted">Status</div><strong class="${stale ? "warn" : ""}">${message}</strong></div>
      </div>
    </div>
  `;
};

const heartbeatAgeSec = () => {
  const heartbeat = data.autopilot?.last_heartbeat;
  if (!heartbeat) return Number.POSITIVE_INFINITY;
  const parsed = new Date(heartbeat);
  if (Number.isNaN(parsed.getTime())) return Number.POSITIVE_INFINITY;
  return Math.max(0, Math.floor((Date.now() - parsed.getTime()) / 1000));
};

const payloadAgeSec = () => {
  const generatedAt = data.runtime?.payload_generated_at || data.autopilot?.payload_generated_at || data.autopilot?.last_heartbeat;
  if (!generatedAt) return Number.POSITIVE_INFINITY;
  const parsed = new Date(generatedAt);
  if (Number.isNaN(parsed.getTime())) return Number.POSITIVE_INFINITY;
  return Math.max(0, Math.floor((Date.now() - parsed.getTime()) / 1000));
};

const staleThresholdSec = () => Number(data.runtime?.stale_after_sec || 20);

const isHeartbeatStale = () => heartbeatAgeSec() > staleThresholdSec() || payloadAgeSec() > staleThresholdSec();

const currentSessionStart = () => normalizeTimestamp(data.autopilot?.started_at || data.runtime?.engine_started_at, false);

const isCurrentSessionRecord = (value, assumeUtcNaive = false) => {
  const sessionStart = currentSessionStart();
  const parsed = normalizeTimestamp(value, assumeUtcNaive);
  if (!sessionStart || !parsed) return true;
  return parsed.getTime() >= sessionStart.getTime();
};

const isPendingExpired = (requestedAt, ttlSec = 15) => {
  if (!requestedAt) return false;
  return (Date.now() - requestedAt) / 1000 > ttlSec;
};

const renderTopBar = () => {
  const p = data.portfolio;
  const autopilot = data.autopilot || {};
  const modeLabel = chartContext.trading_mode_label || (chartContext.trading_mode === "scalping" ? "스켈핑모드" : "단타모드");
  const liveUnrealized = (p.open_positions || []).reduce((sum, position) => {
    const livePnl = calculateLivePositionPnl(position, resolveLivePrice(position.symbol, position));
    return sum + (livePnl ?? Number(position.unrealized_pnl || 0));
  }, 0);
  const systemLabel = autopilot.status === "RETRYING"
    ? `RETRYING x${autopilot.startup_retry_count || 0}`
    : autopilot.status || p.system_state || "-";
  const systemClass = autopilot.status === "RETRYING"
    ? "warn"
    : autopilot.status === "RUNNING"
      ? "good"
      : p.system_state === "RISK_STOP"
        ? "bad"
        : "";
  setText("totalBalance", money(p.total_balance), p.total_balance >= 0 ? "good" : "bad");
  setText("unrealizedPnl", money(liveUnrealized), liveUnrealized >= 0 ? "good" : "bad");
  setText("realizedPnl", money(p.realized_pnl), p.realized_pnl >= 0 ? "good" : "bad");
  setText("dailyPnl", money(p.daily_pnl), p.daily_pnl >= 0 ? "good" : "bad");
  setText("openPositions", String((p.open_positions || []).length));
  setText("tradingMode", modeLabel, chartContext.trading_mode === "scalping" ? "warn" : "good");
  setText("systemState", systemLabel, systemClass);
  setText("marketState", p.market_state || "-");
};

const renderCandidates = () => {
  const container = document.getElementById("candidateList");
  const summary = document.getElementById("candidateSummary");
  container.innerHTML = "";
  const candidates = data.portfolio.candidate_rankings || [];
  const sessionDecisions = safeArray(data.decisions || []).filter((item) => isCurrentSessionRecord(item.timestamp, false));
  const sessionReasonCounts = sessionDecisions.reduce((bucket, decision) => {
      const reason = decision.reason || "unknown";
      bucket[reason] = (bucket[reason] || 0) + 1;
      return bucket;
    }, {});
  const sessionTopReasonEntries = Object.entries(sessionReasonCounts)
    .sort((a, b) => b[1] - a[1])
    .slice(0, 3);
  const topDecisionReasons = sessionTopReasonEntries
    .map(([reason, count]) => `${reason} (${count})`)
    .join(" / ");
  const watchingCount = Number(chartContext.watching_count || chartContext.watching_symbols?.length || resolveFocusSymbols().length || 0);

  summary.innerHTML = `
    <div class="stat-box"><div class="muted">Ready Signals</div><strong>${candidates.length}</strong></div>
    <div class="stat-box"><div class="muted">Top Rejects</div><strong>${topDecisionReasons || "-"}</strong></div>
    <div class="stat-box"><div class="muted">Watching</div><strong>${watchingCount}</strong></div>
  `;

  if (!candidates.length) {
    container.innerHTML = `
      <div class="signal-card signal-empty">
      <div class="signal-empty-title">
          <strong>No active candidates</strong>
          <span class="muted-inline">watching ${watchingCount} symbols</span>
        </div>
        <div class="muted">최근 의사결정 기준으로는 아직 즉시 진입할 만한 신호가 없습니다.</div>
        <div class="reason-list">
          ${sessionTopReasonEntries
            .map(
              ([reason, count]) => `
                <div class="reason-chip">
                  <span>${normalizeReasonTag(reason)}</span>
                  <strong>${count}</strong>
                </div>
              `,
            )
            .join("")}
        </div>
      </div>
    `;
    return;
  }

  candidates.forEach((item, index) => {
    const div = document.createElement("div");
    div.className = "signal-card";
    div.innerHTML = `
      <div class="headline"><strong>#${index + 1} ${item.symbol}</strong><strong>${item.score}</strong></div>
      <div class="signal-grid">
        <div class="metric-line"><span class="muted">Setup</span><strong>${item.side} / ${item.entry_type}</strong></div>
        <div class="metric-line"><span class="muted">Leverage</span><strong>${item.leverage}x</strong></div>
        <div class="metric-line"><span class="muted">Bias</span><strong>${item.direction_bias}</strong></div>
        <div class="metric-line"><span class="muted">Risk</span><strong>${money(item.risk_per_trade || 0)}</strong></div>
      </div>
      <div class="badge-row">
        <span class="badge ${item.score >= 80 ? "good" : "warn"}">${item.score >= 80 ? "strong" : "normal"}</span>
        <span class="badge">${item.side}</span>
        <span class="badge">${item.entry_type}</span>
      </div>
    `;
    container.appendChild(div);
  });
};

const renderModeSwitch = () => {
  const container = document.getElementById("modeSwitch");
  if (!container) return;
  const currentMode = chartContext.trading_mode || "intraday";
  const profile = modeProfileMeta(currentMode);
  const currentLabel = chartContext.trading_mode_label || profile.label;
  const stale = isHeartbeatStale();
  const pendingLabel = modeSwitchPending
    ? stale
      ? "엔진 응답 지연"
      : modeSwitchPending === "scalping"
        ? "스켈핑모드 전환 대기"
        : "단타모드 전환 대기"
    : "즉시 적용";
  container.innerHTML = `
    <div class="mode-switch-card">
      <div class="mode-switch-head">
        <div>
          <div class="mode-switch-title">Mode Switch</div>
          <strong>${currentLabel}</strong>
          <div class="mode-switch-copy">${profile.summary}</div>
        </div>
        <span class="badge ${modeSwitchPending ? "warn" : "good"}">${pendingLabel}</span>
      </div>
      <div class="mode-switch-meta">
        ${profile.bullets.map((item) => `<span class="badge">${item}</span>`).join("")}
      </div>
      <div class="mode-switch-buttons">
        <button
          type="button"
          class="mode-button ${currentMode === "intraday" && !modeSwitchPending ? "active" : ""} ${modeSwitchPending === "intraday" ? "pending" : ""}"
          data-mode-switch="intraday"
          ${modeSwitchPending && !stale ? "disabled" : ""}
        >
          단타모드
        </button>
        <button
          type="button"
          class="mode-button ${currentMode === "scalping" && !modeSwitchPending ? "active" : ""} ${modeSwitchPending === "scalping" ? "pending" : ""}"
          data-mode-switch="scalping"
          ${modeSwitchPending && !stale ? "disabled" : ""}
        >
          스켈핑모드
        </button>
      </div>
    </div>
  `;
};

const renderPositions = () => {
  const container = document.getElementById("positionList");
  container.className = "position-list";
  container.innerHTML = "";

  const positions = safeArray(data.portfolio.open_positions || [])
    .slice()
    .sort((a, b) => {
      const aLive = calculateLivePositionPnl(a, resolveLivePrice(a.symbol, a));
      const bLive = calculateLivePositionPnl(b, resolveLivePrice(b.symbol, b));
      const aPnl = Number.isFinite(aLive) ? aLive : Number(a.unrealized_pnl || 0);
      const bPnl = Number.isFinite(bLive) ? bLive : Number(b.unrealized_pnl || 0);
      return bPnl - aPnl;
    });
  if (!positions.length) {
    container.innerHTML = `
      <div class="position-card">
        <div class="headline"><strong>No open position</strong><span class="muted">flat</span></div>
        <div class="muted">현재는 포지션이 없고, 새 ${chartContext.timeframe || "5"}분봉 기준 신호를 대기 중입니다.</div>
      </div>
    `;
    return;
  }

  positions.forEach((position) => {
    const quote = currentQuotes[position.symbol];
    const livePrice = resolveLivePrice(position.symbol, position);
    const pnl = calculatePositionPnlBreakdown(position, livePrice);
    const displayPnl = pnl.total;
    const currentRegime = liveContextRegime(position);
    const holdFor = durationText(position.entry_time, Date.now(), true);
    const pnlClass = displayPnl >= 0 ? "good" : "bad";
    const stopDistancePct = livePrice
      ? Math.abs(((Number(livePrice) - Number(position.stop_loss)) / Number(livePrice)) * 100)
      : null;
    const tpDistancePct = livePrice
      ? Math.abs(((Number(position.take_profit_1) - Number(livePrice)) / Number(livePrice)) * 100)
      : null;
    const pendingRequestedAt = manualClosePending[position.symbol];
    const isPending = Boolean(pendingRequestedAt) && !isHeartbeatStale() && !isPendingExpired(pendingRequestedAt);
    const div = document.createElement("div");
    div.className = "position-card";
    div.innerHTML = `
        <div class="headline"><strong>${position.symbol}</strong><strong class="${pnlClass}">${money(displayPnl)} <span class="muted-inline">${signedPercentText(pnl.pctOnMargin)}</span></strong></div>
        <div class="badge-row">
          <span class="badge ${position.side === "LONG" ? "good" : "bad"}">${position.side}</span>
          <span class="badge">${position.entry_type}</span>
          <span class="badge">${currentRegime}</span>
          <span class="badge">${position.leverage}x</span>
        </div>
        <div class="price-grid">
          <div class="metric-line"><span class="muted">Entry</span><strong>${numberText(position.entry_price, 4)}</strong></div>
          <div class="metric-line"><span class="muted">Live</span><strong>${livePrice ? numberText(livePrice, 4) : "-"}</strong></div>
        <div class="metric-line"><span class="muted">Stop Dist.</span><strong class="${stopDistancePct !== null && stopDistancePct < 1 ? "bad" : stopDistancePct !== null && stopDistancePct < 3 ? "warn" : ""}">${stopDistancePct !== null ? `${stopDistancePct.toFixed(2)}%` : "-"}</strong></div>
        <div class="metric-line"><span class="muted">TP1 Dist.</span><strong class="${tpDistancePct !== null && tpDistancePct < 1 ? "good" : ""}">${tpDistancePct !== null ? `${tpDistancePct.toFixed(2)}%` : "-"}</strong></div>
        </div>
        <div class="price-grid pnl-grid">
          <div class="metric-line"><span class="muted">Realized</span><strong class="${pnl.realized >= 0 ? "good" : "bad"}">${money(pnl.realized)}</strong></div>
          <div class="metric-line"><span class="muted">Unrealized</span><strong class="${pnl.unrealized >= 0 ? "good" : "bad"}">${money(pnl.unrealized)}</strong></div>
        </div>
        <div class="position-copy">
          <div class="metric-line"><span class="muted">Context</span><strong>${currentRegime}</strong></div>
          <div class="metric-line"><span class="muted">Held</span><strong>${holdFor}</strong></div>
          <div class="metric-line"><span class="muted">Quote Sync</span><strong>${quoteAgeText(position.symbol)}</strong></div>
          <div class="metric-line"><span class="muted">Engine Sync</span><strong class="${isHeartbeatStale() ? "warn" : ""}">${isHeartbeatStale() ? `지연 ${heartbeatAgeSec()}초` : "정상"}</strong></div>
          <div class="badge-row">${tagBadges(reasonTags(position.entry_reason), "")}</div>
        </div>
        <div class="action-row">
        <button type="button" class="action-button" data-close-symbol="${position.symbol}" ${isPending ? "disabled" : ""}>
          ${isPending ? "Closing..." : "Close Position"}
        </button>
      </div>
    `;
    container.appendChild(div);
  });

  container.querySelectorAll("[data-close-symbol]").forEach((button) => {
    button.addEventListener("click", async () => {
      const symbol = button.getAttribute("data-close-symbol");
      if (!symbol) return;
      await requestManualClose(symbol);
    });
  });
};

const calculateLivePositionPnl = (position, livePrice) => {
  const price = normalizePrice(livePrice);
  const averageEntry = normalizePrice(position.average_entry_price);
  const size = Number(position.position_size);
  if (!Number.isFinite(price) || !Number.isFinite(averageEntry) || !Number.isFinite(size) || size <= 0) return null;
  if (position.side === "LONG") {
    return (price - averageEntry) * size;
  }
  return (averageEntry - price) * size;
};

const calculatePositionPnlBreakdown = (position, livePrice) => {
  const realized = Number(position.realized_pnl || 0);
  const liveUnrealized = calculateLivePositionPnl(position, livePrice);
  const unrealized = Number.isFinite(liveUnrealized) ? liveUnrealized : Number(position.unrealized_pnl || 0);
  const capitalBase = Number(position.initial_allocated_capital || position.allocated_capital || 0);
  return {
    realized,
    unrealized,
    total: realized + unrealized,
    pctOnMargin: capitalBase > 0 ? ((realized + unrealized) / capitalBase) * 100 : null,
  };
};

const resolveFocusSymbols = () => {
  if (chartContext.symbols?.length) return chartContext.symbols;
  return [
    ...new Set([
      ...(data.portfolio.open_positions || []).map((item) => item.symbol),
      ...(data.portfolio.candidate_rankings || []).map((item) => item.symbol),
      "BTCUSDT",
    ]),
  ];
};

const resolveChartTabs = () => {
  const priority = [
    ...(data.portfolio.open_positions || []).map((item) => item.symbol),
    ...(data.portfolio.candidate_rankings || []).map((item) => item.symbol),
    selectedSymbol,
    chartContext.default_symbol || "BTCUSDT",
    "ETHUSDT",
    "SOLUSDT",
    "XRPUSDT",
  ].filter(Boolean);
  return [...new Set(priority)].slice(0, 10);
};

const renderChartTabs = () => {
  const tabs = document.getElementById("chartTabs");
  const picker = document.getElementById("symbolPicker");
  if (!tabs || !picker) return;
  tabs.innerHTML = "";
  resolveChartTabs().forEach((symbol) => {
    const tab = document.createElement("button");
    tab.type = "button";
    tab.className = `tab ${symbol === selectedSymbol ? "active" : ""}`;
    tab.textContent = symbol;
    tab.onclick = () => {
      selectedSymbol = symbol;
      renderChartTabs();
      renderLiveStrip();
      renderOverlay();
      renderTradingViewChart();
      fetchLiveQuote(selectedSymbol);
    };
    tabs.appendChild(tab);
  });

  const allSymbols = resolveFocusSymbols();
  picker.innerHTML = allSymbols
    .map((symbol) => `<option value="${symbol}" ${symbol === selectedSymbol ? "selected" : ""}>${symbol}</option>`)
    .join("");
  picker.onchange = (event) => {
    const nextSymbol = event?.target?.value;
    if (!nextSymbol) return;
    selectedSymbol = nextSymbol;
    renderChartTabs();
    renderLiveStrip();
    renderOverlay();
    renderTradingViewChart();
    fetchLiveQuote(selectedSymbol);
  };
};

const renderOverlay = () => {
  const overlay = document.getElementById("overlayInfo");
  const position = (data.portfolio.open_positions || []).find((item) => item.symbol === selectedSymbol);
  const candidate = (data.portfolio.candidate_rankings || []).find((item) => item.symbol === selectedSymbol);
  const quote = currentQuotes[selectedSymbol];
  const livePrice = resolveLivePrice(selectedSymbol, position);
  if (position) {
    const pnl = calculatePositionPnlBreakdown(position, livePrice);
    overlay.innerHTML = `
      <div class="stat-box"><div class="muted">Entry</div><strong>${numberText(position.entry_price, 4)}</strong></div>
      <div class="stat-box"><div class="muted">Live Price</div><strong>${livePrice ? numberText(livePrice, 4) : "-"}</strong></div>
      <div class="stat-box"><div class="muted">Stop / TP1</div><strong>${numberText(position.stop_loss, 4)} / ${numberText(position.take_profit_1, 4)}</strong></div>
      <div class="stat-box"><div class="muted">TP2 / Lev</div><strong>${numberText(position.take_profit_2, 4)} / ${position.leverage}x</strong></div>
      <div class="stat-box"><div class="muted">Score / Setup</div><strong>${position.score} / ${position.entry_type}</strong></div>
      <div class="stat-box"><div class="muted">Trade PnL</div><strong class="${pnl.total >= 0 ? "good" : "bad"}">${money(pnl.total)}</strong></div>
    `;
    return;
  }
  if (candidate) {
    overlay.innerHTML = `
      <div class="stat-box"><div class="muted">Candidate</div><strong>${candidate.symbol}</strong></div>
      <div class="stat-box"><div class="muted">Live Price</div><strong>${livePrice ? numberText(livePrice, 4) : "-"}</strong></div>
      <div class="stat-box"><div class="muted">Side / Type</div><strong>${candidate.side} / ${candidate.entry_type}</strong></div>
      <div class="stat-box"><div class="muted">Score / Lev</div><strong>${candidate.score} / ${candidate.leverage}x</strong></div>
      <div class="stat-box"><div class="muted">Bias</div><strong>${candidate.direction_bias}</strong></div>
    `;
    return;
  }
  overlay.innerHTML = `
    <div class="stat-box"><div class="muted">Symbol</div><strong>${selectedSymbol}</strong></div>
    <div class="stat-box"><div class="muted">Status</div><strong>No active signal</strong></div>
  `;
};

const renderChartLevels = () => {
  const container = document.getElementById("chartLevels");
  if (!container) return;
  const position = (data.portfolio.open_positions || []).find((item) => item.symbol === selectedSymbol);
  const candidate = (data.portfolio.candidate_rankings || []).find((item) => item.symbol === selectedSymbol);
  const livePrice = resolveLivePrice(selectedSymbol, position);

  let levels = [];
  if (position) {
    levels = [
      { key: "stop", label: "SL", value: Number(position.stop_loss) },
      { key: "be", label: "BE", value: Number(position.average_entry_price) },
      { key: "entry", label: "Entry", value: Number(position.entry_price) },
      { key: "tp1", label: "TP1", value: Number(position.take_profit_1) },
      { key: "tp2", label: "TP2", value: Number(position.take_profit_2) },
    ];
    if (Number.isFinite(Number(livePrice))) {
      levels.push({ key: "live", label: "Live", value: Number(livePrice) });
    }
  } else if (candidate) {
    levels = [
      { key: "stop", label: "SL", value: Number(candidate.stop_loss || 0) },
      { key: "entry", label: "Entry", value: Number(candidate.entry_price || 0) },
      { key: "tp1", label: "TP1", value: Number(candidate.take_profit_1 || 0) },
      { key: "tp2", label: "TP2", value: Number(candidate.take_profit_2 || 0) },
    ];
    if (Number.isFinite(Number(livePrice))) {
      levels.push({ key: "live", label: "Live", value: Number(livePrice) });
    }
  }

  levels = levels.filter((item) => Number.isFinite(item.value) && item.value > 0);
  if (!levels.length) {
    container.innerHTML = "";
    return;
  }

  const values = levels.map((item) => item.value);
  const min = Math.min(...values);
  const max = Math.max(...values);
  const range = max - min || max * 0.01 || 1;
  const positionPct = (value) => ((value - min) / range) * 100;

  container.innerHTML = `
    <div class="level-track">
      ${levels
        .map(
          (item) => `
            <span
              class="level-marker ${item.key}"
              style="left:${positionPct(item.value).toFixed(2)}%; width:${item.key === "live" ? "4px" : "3px"}"
              title="${item.label} ${numberText(item.value, 4)}"
            ></span>
          `,
        )
        .join("")}
    </div>
    <div class="level-legend">
      ${levels
        .sort((a, b) => a.value - b.value)
        .map((item) => `<span class="level-chip ${item.key}">${item.label} ${numberText(item.value, 4)}</span>`)
        .join("")}
    </div>
  `;
};

const renderTradingViewChart = () => {
  const signature = [
    selectedSymbol,
    chartContext.timeframe || "-",
    chartContext.tv_symbols?.[selectedSymbol] || "-",
  ].join("|");
  if (lastChartSignature === signature) return;
  const container = document.getElementById("tvChart");
  if (!container) return;
  container.innerHTML = "";
  const tvSymbols = chartContext.tv_symbols || {};
  const tvSymbol = tvSymbols[selectedSymbol] || `BYBIT:${selectedSymbol}.P`;
  renderExternalChart(container, tvSymbol);
  lastChartSignature = signature;
};

const renderLiveStrip = () => {
  const container = document.getElementById("liveStrip");
  if (!container) return;
  container.className = "live-strip quote-hero";
  const quote = currentQuotes[selectedSymbol] || {};
  const position = (data.portfolio.open_positions || []).find((item) => item.symbol === selectedSymbol);
  const livePrice = resolveLivePrice(selectedSymbol, position);
  const pnl = position ? calculatePositionPnlBreakdown(position, livePrice) : null;
  const priceClass = Number(quote.price24hPcnt) >= 0 ? "good" : "bad";
  const pnlClass = (pnl?.total ?? 0) >= 0 ? "good" : "bad";

  container.innerHTML = `
    <div class="micro-box">
      <div class="label">Selected</div>
      <div class="value">${selectedSymbol}</div>
    </div>
    <div class="micro-box">
      <div class="label">Last Price</div>
      <div class="value ${priceClass}">${livePrice ? numberText(livePrice, 4) : "-"}</div>
    </div>
    <div class="micro-box">
      <div class="label">Mark Price</div>
      <div class="value">${normalizePrice(quote.markPrice) ? numberText(quote.markPrice, 4) : livePrice ? numberText(livePrice, 4) : "-"}</div>
    </div>
    <div class="micro-box">
      <div class="label">24H Change</div>
      <div class="value ${priceClass}">${quote.price24hPcnt ? percentText(quote.price24hPcnt) : "-"}</div>
    </div>
      <div class="micro-box">
        <div class="label">Trade PnL</div>
        <div class="value ${position ? pnlClass : ""}">${position ? money(pnl?.total ?? 0) : "-"}</div>
      </div>
      <div class="micro-box">
        <div class="label">Realized / Unrlzd</div>
        <div class="value">${position ? `${money(pnl?.realized ?? 0)} / ${money(pnl?.unrealized ?? 0)}` : "-"}</div>
      </div>
      <div class="micro-box">
        <div class="label">Quote Sync</div>
        <div class="value">${quoteAgeText(selectedSymbol)}</div>
      </div>
    `;
};

const renderRiskBanner = () => {
  const container = document.getElementById("riskBanner");
  if (!container) return;
  const openPositions = data.portfolio.open_positions || [];
  const marketState = data.portfolio.market_state || "-";
  const marketTimestamp = chartContext.market_timestamp || data.portfolio.timestamp;
  const systemState = data.portfolio.system_state || "-";
  const autopilot = data.autopilot || {};
  const exposure = data.exposures || {};
  const signalQuality = data.analytics?.signal_quality_distribution || {};
  const fakeSignals = signalQuality.fake_signal || 0;
  const realSignals = signalQuality.real_signal || 0;
  const warmupRemainingSec = Number(chartContext.startup_entry_cooldown_remaining_sec || 0);

  let tone = "ok";
  let message = `System ${systemState} / regime ${marketState}`;
  if (warmupRemainingSec > 0) {
    tone = "warn";
    message = `시작 워밍업 중입니다. 신규 진입은 ${warmupRemainingSec}초 후부터 허용됩니다.`;
  } else if (systemState === "RISK_STOP") {
    tone = "bad";
    message = "Risk stop active. New entries should be blocked.";
  } else if (autopilot.status === "RETRYING") {
    tone = "warn";
    message = "Market data reconnecting. Engine is alive but market data bootstrap is retrying.";
  } else if (isHeartbeatStale()) {
    tone = "warn";
    message = `Engine sync is stale. Last heartbeat ${heartbeatAgeSec()}s ago.`;
  } else if (marketState === "high_volatility" || marketState === "event_risk") {
    tone = "warn";
    message = `Volatility warning: ${marketState}. Position size should stay defensive.`;
  } else if (fakeSignals > realSignals) {
    tone = "warn";
    message = "Recent signal quality is noisy. Favor confirmation over frequency.";
  }

  container.innerHTML = `
    <div class="banner ${tone}">${message}</div>
    <div class="stat-box">
      <div class="metric-line"><span class="muted">Open / Long Notional / Short Notional</span><strong>${openPositions.length} / ${exposure.long_exposure_pct || 0}% / ${exposure.short_exposure_pct || 0}%</strong></div>
    </div>
    <div class="stat-box">
      <div class="metric-line"><span class="muted">Autopilot / Heartbeat</span><strong class="${autopilot.status === "RETRYING" ? "warn" : autopilot.status === "RUNNING" ? "good" : ""}">${autopilot.status || "-"} / ${dateTimeText(autopilot.last_heartbeat)}</strong></div>
      <div class="metric-line"><span class="muted">Market Bar / Sync</span><strong>${dateTimeText(marketTimestamp, true)} / ${relativeTimeText(marketTimestamp, true)}</strong></div>
      <div class="metric-line"><span class="muted">Retries / Last Retry</span><strong class="${autopilot.status === "RETRYING" ? "warn" : ""}">${autopilot.startup_retry_count || 0} / ${dateTimeText(autopilot.last_retry_at)}</strong></div>
      <div class="metric-line"><span class="muted">Next Retry / Error</span><strong class="${autopilot.status === "RETRYING" ? "warn" : ""}">${autopilot.next_retry_delay_sec || 0}s / ${autopilot.last_error || "-"}</strong></div>
    </div>
  `;
};

const renderTradeHistory = () => {
  const container = document.getElementById("tradeHistory");
  const status = document.getElementById("historyStatus");
  container.innerHTML = "";
  const trades = safeArray(data.trade_history || [])
    .filter((trade) => isCurrentSessionRecord(trade.exit_time || trade.entry_time, true))
    .slice()
    .sort((a, b) => {
      const aTime = normalizeTimestamp(a.exit_time || a.entry_time || 0, true)?.getTime?.() ?? 0;
      const bTime = normalizeTimestamp(b.exit_time || b.entry_time || 0, true)?.getTime?.() ?? 0;
      return bTime - aTime;
    });

  if (status) {
    const portfolioTimestamp = data.portfolio?.timestamp;
    status.textContent = `현재 세션 기준 / 마지막 반영 ${dateTimeText(portfolioTimestamp, true)} / ${relativeTimeText(portfolioTimestamp, true)}`;
  }

  if (!trades.length) {
    container.innerHTML = `<div class="item"><div class="muted">현재 세션에서 아직 종료된 거래가 없습니다.</div></div>`;
    return;
  }

  trades.forEach((trade, index) => {
    const pnlClass = trade.pnl >= 0 ? "good" : "bad";
    const entryAt = trade.entry_time;
    const exitAt = trade.exit_time || trade.entry_time;
    const heldFor = durationText(entryAt, exitAt, true);
    const tradePct = Number.isFinite(Number(trade.pnl_pct_on_margin))
      ? Number(trade.pnl_pct_on_margin)
      : Number(trade.pnl_pct_on_equity);
    const div = document.createElement("div");
    div.className = "item";
    div.innerHTML = `
      <div class="trade-header">
        <div class="trade-meta">
          <div class="headline">
            <strong>${trade.symbol}</strong>
            <strong class="${pnlClass}">${money(trade.pnl)} <span class="muted-inline">${signedPercentText(tradePct)}</span></strong>
          </div>
          <div class="trade-copy">
            ${index === 0 ? '<span class="badge warn">latest</span>' : ""}
            <span class="badge ${trade.side === "LONG" ? "good" : "bad"}">${trade.side}</span>
            <span class="badge">${trade.entry_type}</span>
            <span class="badge">score ${trade.score}</span>
            <span class="badge">${trade.exit_reason}</span>
          </div>
        </div>
      </div>
      <div class="trade-time">
        <span>종료 ${dateTimeText(exitAt, true)}</span>
        <span>보유 ${heldFor} / ${relativeTimeText(exitAt, true)}</span>
      </div>
    `;
    container.appendChild(div);
  });
};

const renderEvents = () => {
  const container = document.getElementById("eventLogs");
  container.innerHTML = "";
  safeArray(data.events || [])
    .filter((event) => isCurrentSessionRecord(event.timestamp, false))
    .slice(-20)
    .reverse()
    .forEach((event) => {
    const div = document.createElement("div");
    div.className = "item";
    div.innerHTML = `
      <div class="headline"><strong>${event.category}</strong><span class="muted">${event.symbol || "-"}</span></div>
      <div>${event.message}</div>
      <div class="muted">${event.level} / ${dateTimeText(event.timestamp)}</div>
    `;
    container.appendChild(div);
  });
};

const renderDecisions = () => {
  const container = document.getElementById("decisionLogs");
  container.innerHTML = "";
  safeArray(data.decisions || [])
    .filter((decision) => isCurrentSessionRecord(decision.timestamp, false))
    .slice(-20)
    .reverse()
    .forEach((decision) => {
    const div = document.createElement("div");
    div.className = "item";
    div.innerHTML = `
      <div class="headline"><strong>${decision.symbol}</strong><span class="muted">${decision.action}</span></div>
      <div>${decision.reason}</div>
      <div class="muted">${dateTimeText(decision.timestamp)} / ${decision.regime} / ${decision.direction_bias} / score: ${decision.score ?? "-"}</div>
    `;
    container.appendChild(div);
  });
};

const renderPerformance = () => {
  const container = document.getElementById("performance");
  const exposureBox = document.getElementById("exposures");
  const lossBox = document.getElementById("lossAnalysis");
  const autopilotBox = document.getElementById("autopilotStatus");
  const analytics = data.analytics || {};
  const decisionAnalytics = data.decision_analytics || {};
  const exposures = data.exposures || {};
  const autopilot = data.autopilot || {};
  const groupExposure = Object.entries(exposures.group_exposure_pct || {})
    .map(([key, value]) => `${key}: ${value}%`)
    .join(" / ");
  const lossCauses = Object.entries(analytics.loss_cause_distribution || {})
    .map(([key, value]) => `${key}: ${value}`)
    .join(" / ");
  const lossTags = Object.entries(analytics.loss_tag_distribution || {})
    .map(([key, value]) => `${key}: ${value}`)
    .join(" / ");
  const winCauses = Object.entries(analytics.win_cause_distribution || {})
    .map(([key, value]) => `${key}: ${value}`)
    .join(" / ");
  const winTags = Object.entries(analytics.win_tag_distribution || {})
    .map(([key, value]) => `${key}: ${value}`)
    .join(" / ");
  const signalQuality = Object.entries(analytics.signal_quality_distribution || {})
    .map(([key, value]) => `${key}: ${value}`)
    .join(" / ");
  container.innerHTML = `
    <div class="stat-box"><div class="muted">Trade Count</div><strong>${analytics.trade_count || 0}</strong></div>
    <div class="stat-box"><div class="muted">Strategy Trades</div><strong>${analytics.strategy_trade_count || 0}</strong></div>
    <div class="stat-box"><div class="muted">Manual Exits</div><strong>${analytics.manual_exit_count || 0}</strong></div>
    <div class="stat-box"><div class="muted">Win Rate</div><strong>${analytics.win_rate || 0}%</strong></div>
    <div class="stat-box"><div class="muted">Avg PnL</div><strong>${money(analytics.avg_pnl || 0)}</strong></div>
    <div class="stat-box"><div class="muted">Avg Score</div><strong>${analytics.avg_score || 0}</strong></div>
    <div class="stat-box"><div class="muted">Profit Factor</div><strong>${metricText(analytics.profit_factor)}</strong></div>
    <div class="stat-box"><div class="muted">Expectancy</div><strong>${money(analytics.expectancy || 0)}</strong></div>
    <div class="stat-box"><div class="muted">Decision Count</div><strong>${decisionAnalytics.total || 0}</strong></div>
  `;
  exposureBox.innerHTML = `
    <div class="stat-box"><div class="muted">Long Notional Exposure</div><strong>${exposures.long_exposure_pct || 0}%</strong></div>
    <div class="stat-box"><div class="muted">Short Notional Exposure</div><strong>${exposures.short_exposure_pct || 0}%</strong></div>
    <div class="stat-box"><div class="muted">Group Notional Exposure</div><strong>${groupExposure || "-"}</strong></div>
  `;
  lossBox.innerHTML = `
    <div class="stat-box"><div class="muted">Loss Causes</div><strong>${lossCauses || "-"}</strong></div>
    <div class="stat-box"><div class="muted">Loss Tags</div><strong>${lossTags || "-"}</strong></div>
    <div class="stat-box"><div class="muted">Win Causes</div><strong>${winCauses || "-"}</strong></div>
    <div class="stat-box"><div class="muted">Win Tags</div><strong>${winTags || "-"}</strong></div>
    <div class="stat-box"><div class="muted">Signal Quality</div><strong>${signalQuality || "-"}</strong></div>
  `;
  const latestApplied = autopilot.latest_applied_change
    ? `${autopilot.latest_applied_change.field}: ${autopilot.latest_applied_change.old} -> ${autopilot.latest_applied_change.new}`
    : "-";
  const reviewState = autopilot.latest_review ? "current session review" : "no fresh review yet";
  autopilotBox.innerHTML = `
    <div class="stat-box"><div class="muted">Autopilot</div><strong>${autopilot.status || "-"}</strong></div>
    <div class="stat-box"><div class="muted">Session Scope</div><strong>${autopilot.session_scope || "-"}</strong></div>
    <div class="stat-box"><div class="muted">Heartbeat</div><strong>${dateTimeText(autopilot.last_heartbeat)}</strong></div>
    <div class="stat-box"><div class="muted">Retries</div><strong>${autopilot.startup_retry_count || 0}</strong></div>
    <div class="stat-box"><div class="muted">Last Retry</div><strong>${dateTimeText(autopilot.last_retry_at)}</strong></div>
    <div class="stat-box"><div class="muted">Next Retry</div><strong>${autopilot.next_retry_delay_sec || 0}s</strong></div>
    <div class="stat-box"><div class="muted">Last Error</div><strong>${autopilot.last_error || "-"}</strong></div>
    <div class="stat-box"><div class="muted">Bars Processed</div><strong>${autopilot.bars_processed || 0}</strong></div>
    <div class="stat-box"><div class="muted">Applied Changes</div><strong>${autopilot.applied_changes_total || 0}</strong></div>
    <div class="stat-box"><div class="muted">Last Review</div><strong>${dateTimeText(autopilot.last_review_at)}</strong></div>
    <div class="stat-box"><div class="muted">Review Status</div><strong>${reviewState}</strong></div>
    <div class="stat-box"><div class="muted">Latest Patch</div><strong>${latestApplied}</strong></div>
  `;
};

const renderBottomTabs = () => {
  document.querySelectorAll("#bottomTabs .tab").forEach((button) => {
    button.classList.toggle("active", button.dataset.view === activeBottomView);
  });
  document.querySelectorAll(".view-panel").forEach((panel) => {
    panel.classList.toggle("active", panel.id === `view-${activeBottomView}`);
  });
};

const renderAll = () => {
  chartContext = data.chart_context || {};
  if (!resolveFocusSymbols().includes(selectedSymbol)) {
    selectedSymbol = chartContext.default_symbol || resolveFocusSymbols()[0] || "BTCUSDT";
    lastChartSignature = "";
  }
  renderTopBar();
  renderCandidates();
  renderRiskBanner();
  renderModeSwitch();
  renderPositions();
  renderChartTabs();
  renderLiveStrip();
  renderChartLevels();
  renderOverlay();
  renderTradeHistory();
  renderEvents();
  renderDecisions();
  renderPerformance();
  renderBottomTabs();
  renderTradingViewChart();
};

const parseDashboardPayload = (text) => {
  const prefix = "window.__PAPER_TRADING_STATE__ = ";
  if (!text.startsWith(prefix)) return null;
  const jsonText = text.slice(prefix.length).trim().replace(/;\s*$/, "");
  return JSON.parse(jsonText);
};

const refreshDashboardData = async () => {
  if (dashboardRefreshInFlight) return;
  dashboardRefreshInFlight = true;
  try {
    const response = await fetch(`/dashboard/data.js?ts=${Date.now()}`, { cache: "no-store" });
    const text = await response.text();
    const parsed = parseDashboardPayload(text);
    if (!parsed) return;
    data = parsed;
    lastDashboardRefreshAt = Date.now();
    chartContext = data.chart_context || {};
    const sessionId = data.autopilot?.session_id || data.runtime?.session_id || "";
    if (sessionId && sessionId !== lastSessionId) {
      lastSessionId = sessionId;
      manualClosePending = {};
      modeSwitchPending = "";
      modeSwitchRequestedAt = 0;
      lastChartSignature = "";
    }
    if (modeSwitchPending && (chartContext.trading_mode === modeSwitchPending || isHeartbeatStale() || isPendingExpired(modeSwitchRequestedAt))) {
      modeSwitchPending = "";
      modeSwitchRequestedAt = 0;
    }
    if (chartContext.market_data_source === "offline_simulated") {
      Object.entries(chartContext.latest_prices || {}).forEach(([symbol, price]) => {
        const numeric = Number(price);
        if (!Number.isFinite(numeric) || numeric <= 0) return;
        currentQuotes[symbol] = {
          lastPrice: numeric,
          markPrice: numeric,
          price24hPcnt: 0,
          source: "offline_simulated",
          updatedAt: Date.now(),
        };
      });
    }
    const openSymbols = new Set((data.portfolio.open_positions || []).map((item) => item.symbol));
    Object.keys(manualClosePending).forEach((symbol) => {
      if (!openSymbols.has(symbol) || isHeartbeatStale() || isPendingExpired(manualClosePending[symbol])) {
        delete manualClosePending[symbol];
      }
    });
    renderAll();
  } catch {
    // Keep the last rendered state if refresh fails.
  } finally {
    dashboardRefreshInFlight = false;
  }
};

const requestManualClose = async (symbol) => {
  const confirmed = window.confirm(`${symbol} 포지션을 현재가 기준으로 종료할까요?`);
  if (!confirmed) return;
  manualClosePending[symbol] = Date.now();
  renderPositions();
  try {
    const response = await fetch("/api/manual-close", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ symbol }),
    });
    const payload = await response.json();
    if (!payload?.ok) {
      throw new Error(payload?.error || "manual_close_failed");
    }
  } catch (error) {
    delete manualClosePending[symbol];
    renderPositions();
    window.alert(`수동 종료 요청 실패: ${error?.message || error}`);
  }
};

const requestModeSwitch = async (mode) => {
  if (!mode || mode === chartContext.trading_mode) return;
  modeSwitchPending = mode;
  modeSwitchRequestedAt = Date.now();
  renderModeSwitch();
  try {
    const response = await fetch("/api/trading-mode", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode }),
    });
    const payload = await response.json();
    if (!payload?.ok) {
      throw new Error(payload?.error || "mode_switch_failed");
    }
  } catch (error) {
    modeSwitchPending = "";
    modeSwitchRequestedAt = 0;
    renderModeSwitch();
    window.alert(`모드 전환 요청 실패: ${error?.message || error}`);
  }
};

const fetchQuoteFromBybit = async (symbol) => {
  const response = await fetch(`https://api.bybit.com/v5/market/tickers?category=linear&symbol=${symbol}`, {
    cache: "no-store",
  });
  const payload = await response.json();
  const quote = payload?.result?.list?.[0];
  if (!quote) throw new Error("bybit_quote_missing");
  const lastPrice = normalizePrice(quote.lastPrice);
  const markPrice = normalizePrice(quote.markPrice) || lastPrice;
  if (!lastPrice) throw new Error("bybit_quote_invalid");
  return {
    lastPrice,
    markPrice,
    price24hPcnt: Number(quote.price24hPcnt),
    source: "bybit",
  };
};

const fetchQuoteFromBinance = async (symbol) => {
  const [tickerRes, premiumRes] = await Promise.all([
    fetch(`https://fapi.binance.com/fapi/v1/ticker/24hr?symbol=${symbol}`, { cache: "no-store" }),
    fetch(`https://fapi.binance.com/fapi/v1/premiumIndex?symbol=${symbol}`, { cache: "no-store" }),
  ]);
  const ticker = await tickerRes.json();
  const premium = await premiumRes.json();
  const lastPrice = normalizePrice(ticker?.lastPrice);
  const markPrice = normalizePrice(premium?.markPrice) || lastPrice;
  if (!lastPrice) throw new Error("binance_quote_missing");
  return {
    lastPrice,
    markPrice,
    price24hPcnt: Number(ticker.priceChangePercent || 0) / 100,
    source: "binance",
  };
};

const fetchLiveQuote = async (symbol) => {
  const preferredSource = chartContext.market_data_source || "bybit";
  if (preferredSource === "offline_simulated") {
    const latestPrice = Number(chartContext.latest_prices?.[symbol]);
    if (Number.isFinite(latestPrice) && latestPrice > 0) {
      currentQuotes[symbol] = {
        lastPrice: latestPrice,
        markPrice: latestPrice,
        price24hPcnt: 0,
        source: "offline_simulated",
        updatedAt: Date.now(),
      };
      renderLiveStrip();
      renderOverlay();
      renderPositions();
    }
    return;
  }
  const providers = preferredSource === "binance"
    ? [fetchQuoteFromBinance, fetchQuoteFromBybit]
    : [fetchQuoteFromBybit, fetchQuoteFromBinance];

  for (const provider of providers) {
    try {
      const quote = await provider(symbol);
      currentQuotes[symbol] = {
        ...quote,
        updatedAt: Date.now(),
      };
      renderLiveStrip();
      renderOverlay();
      renderPositions();
      return;
    } catch {
      // Try next provider.
    }
  }
};

const refreshLiveQuotes = async () => {
  const symbols = [...new Set([selectedSymbol, ...(data.portfolio.open_positions || []).map((item) => item.symbol)])];
  await Promise.all(symbols.map((symbol) => fetchLiveQuote(symbol)));
};

const startLiveQuoteLoop = () => {
  if (liveQuoteIntervalId) clearInterval(liveQuoteIntervalId);
  refreshLiveQuotes();
  liveQuoteIntervalId = setInterval(refreshLiveQuotes, 1000);
};

const refreshPositionUi = () => {
  renderPositions();
  renderLiveStrip();
  renderOverlay();
  renderChartLevels();
  renderRiskBanner();
};

const startUiRefreshLoop = () => {
  if (uiRefreshIntervalId) clearInterval(uiRefreshIntervalId);
  refreshPositionUi();
  uiRefreshIntervalId = setInterval(refreshPositionUi, 1000);
};

renderAll();
startLiveQuoteLoop();
startUiRefreshLoop();
setInterval(refreshDashboardData, 1000);
document.querySelectorAll("#bottomTabs .tab").forEach((button) => {
  button.addEventListener("click", () => {
    activeBottomView = button.dataset.view || "history";
    renderBottomTabs();
  });
});
document.addEventListener("click", (event) => {
  const target = event.target;
  if (!(target instanceof HTMLElement)) return;
  const mode = target.dataset.modeSwitch;
  if (mode) {
    requestModeSwitch(mode);
  }
});
