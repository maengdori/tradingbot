from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class RiskConfig:
    account_balance: float = 10_000.0
    risk_per_trade_min: float = 0.005
    risk_per_trade_max: float = 0.009
    daily_max_loss_pct: float = 0.03
    max_consecutive_losses: int = 4
    max_open_positions: int = 6
    max_total_long_exposure: float = 0.55
    max_total_short_exposure: float = 0.55
    max_symbol_group_exposure: float = 0.30
    abnormal_volatility_atr_ratio: float = 2.6
    high_volatility_size_factor: float = 0.65
    event_risk_size_factor: float = 0.35
    breakeven_after_tp1: bool = True


@dataclass(slots=True)
class StrategyConfig:
    mode_profile: str = "intraday"
    score_reject_threshold: int = 66
    score_strong_threshold: int = 80
    pullback_volume_factor: float = 1.02
    breakout_volume_factor: float = 1.12
    reversal_volume_factor: float = 1.35
    stop_atr_multiple: float = 1.2
    tp1_rr: float = 1.4
    tp2_rr: float = 2.5
    trailing_trigger_rr: float = 1.4
    min_candles_ready: int = 60
    top_candidates_per_cycle: int = 2


@dataclass(slots=True)
class ExecutionConfig:
    mode_profile: str = "intraday"
    base_slippage_bps: float = 4.0
    high_vol_slippage_bps: float = 9.0
    startup_entry_cooldown_sec: int = 0
    partial_fill_enabled: bool = True
    partial_fill_ratio: float = 0.75
    tp1_close_ratio: float = 0.5
    trailing_activation_rr: float = 1.4
    quote_exit_enabled: bool = False
    quote_take_profit_rr: float = 0.0
    quote_profit_exit_min_bars: int = 0
    quote_stop_loss_rr: float = 0.0
    quote_retrace_trigger_rr: float = 0.0
    quote_retrace_exit_rr: float = 0.0
    stale_exit_min_bars: int = 4
    stale_exit_mfe_floor_rr: float = 0.22
    stale_exit_drawdown_rr: float = 0.55
    stale_exit_time_stop_bars: int = 7
    stale_exit_time_stop_loss_rr: float = 0.15
    stale_exit_mfe_mae_ratio: float = 0.2
    max_holding_bars: int = 30


@dataclass(slots=True)
class LeverageConfig:
    max_leverage: int = 30
    min_leverage: int = 2
    base_leverage: int = 7


@dataclass(slots=True)
class ExchangeConfig:
    venue: str = "bybit_linear"
    rest_base_url: str = "https://api.bybit.com"
    fallback_rest_base_urls: list[str] = field(
        default_factory=lambda: [
            "https://api.bytick.com",
            "https://api.bybit.nl",
        ]
    )
    category: str = "linear"
    kline_interval: str = "5"
    market_window_bars: int = 180
    request_timeout_sec: int = 15
    offline_bar_interval_sec: int = 300


@dataclass(slots=True)
class AutopilotConfig:
    enabled: bool = True
    snapshot_interval_sec: int = 60
    min_closed_trades_for_review: int = 12
    min_new_closed_trades_for_review: int = 4
    review_cooldown_bars: int = 6
    max_auto_changes_per_day: int = 2
    auto_apply_improvements: bool = True
    min_score_delta: float = 0.2
    min_profit_factor_delta: float = 0.05
    min_expectancy_delta: float = 1.0
    allowed_fields: list[str] = field(
        default_factory=lambda: [
            "strategy.breakout_volume_factor",
            "strategy.pullback_volume_factor",
            "strategy.score_reject_threshold",
            "strategy.top_candidates_per_cycle",
            "risk.risk_per_trade_max",
            "leverage.base_leverage",
        ]
    )


@dataclass(slots=True)
class EngineConfig:
    trading_mode: str = "intraday"
    symbols: list[str] = field(
        default_factory=lambda: [
            "BTCUSDT",
            "ETHUSDT",
            "BNBUSDT",
            "SOLUSDT",
            "XRPUSDT",
            "ADAUSDT",
            "DOGEUSDT",
            "AVAXUSDT",
            "LINKUSDT",
            "LTCUSDT",
            "BCHUSDT",
            "DOTUSDT",
            "TRXUSDT",
            "APTUSDT",
            "ATOMUSDT",
            "NEARUSDT",
            "SUIUSDT",
            "OPUSDT",
            "ARBUSDT",
            "INJUSDT",
            "FILUSDT",
            "ETCUSDT",
            "UNIUSDT",
            "AAVEUSDT",
            "TONUSDT",
            "SEIUSDT",
            "JUPUSDT",
            "WIFUSDT",
            "PEPEUSDT",
            "SHIBUSDT",
            "FLOKIUSDT",
            "BONKUSDT",
            "RUNEUSDT",
            "ICPUSDT",
            "HBARUSDT",
            "ALGOUSDT",
            "VETUSDT",
            "XLMUSDT",
            "ENAUSDT",
            "TAOUSDT",
            "CRVUSDT",
            "MKRUSDT",
            "PENDLEUSDT",
            "GRTUSDT",
            "KASUSDT",
            "FTMUSDT",
            "EOSUSDT",
            "ZECUSDT",
            "RNDRUSDT",
            "IMXUSDT",
            "ONDOUSDT",
            "TIAUSDT",
            "PYTHUSDT",
            "DYDXUSDT",
            "MATICUSDT",
            "APEUSDT",
            "SNXUSDT",
            "COMPUSDT",
            "GMXUSDT",
            "LDOUSDT",
        ]
    )
    symbol_groups: dict[str, str] = field(
        default_factory=lambda: {
            "BTCUSDT": "majors",
            "ETHUSDT": "majors",
            "BNBUSDT": "majors",
            "TONUSDT": "majors",
            "SOLUSDT": "layer1",
            "ADAUSDT": "layer1",
            "AVAXUSDT": "layer1",
            "APTUSDT": "layer1",
            "ATOMUSDT": "layer1",
            "NEARUSDT": "layer1",
            "SUIUSDT": "layer1",
            "SEIUSDT": "layer1",
            "ICPUSDT": "layer1",
            "ALGOUSDT": "layer1",
            "VETUSDT": "layer1",
            "KASUSDT": "layer1",
            "FTMUSDT": "layer1",
            "TIAUSDT": "layer1",
            "IMXUSDT": "layer1",
            "XRPUSDT": "payments",
            "DOGEUSDT": "payments",
            "TRXUSDT": "payments",
            "HBARUSDT": "payments",
            "XLMUSDT": "payments",
            "LINKUSDT": "beta",
            "LTCUSDT": "beta",
            "BCHUSDT": "beta",
            "DOTUSDT": "beta",
            "OPUSDT": "beta",
            "ARBUSDT": "beta",
            "INJUSDT": "beta",
            "FILUSDT": "beta",
            "ETCUSDT": "beta",
            "RUNEUSDT": "beta",
            "EOSUSDT": "beta",
            "ZECUSDT": "beta",
            "RNDRUSDT": "beta",
            "PYTHUSDT": "beta",
            "DYDXUSDT": "beta",
            "MATICUSDT": "beta",
            "APEUSDT": "beta",
            "SNXUSDT": "beta",
            "COMPUSDT": "beta",
            "GMXUSDT": "beta",
            "UNIUSDT": "defi",
            "AAVEUSDT": "defi",
            "JUPUSDT": "defi",
            "ENAUSDT": "defi",
            "CRVUSDT": "defi",
            "MKRUSDT": "defi",
            "PENDLEUSDT": "defi",
            "ONDOUSDT": "defi",
            "LDOUSDT": "defi",
            "WIFUSDT": "meme",
            "PEPEUSDT": "meme",
            "SHIBUSDT": "meme",
            "FLOKIUSDT": "meme",
            "BONKUSDT": "meme",
            "TAOUSDT": "ai",
            "GRTUSDT": "ai",
        }
    )
    risk: RiskConfig = field(default_factory=RiskConfig)
    strategy: StrategyConfig = field(default_factory=StrategyConfig)
    execution: ExecutionConfig = field(default_factory=ExecutionConfig)
    leverage: LeverageConfig = field(default_factory=LeverageConfig)
    exchange: ExchangeConfig = field(default_factory=ExchangeConfig)
    autopilot: AutopilotConfig = field(default_factory=AutopilotConfig)
    output_dir: str = "output"
    decision_log_limit: int = 5000


def apply_trading_mode(config: EngineConfig) -> EngineConfig:
    mode = (config.trading_mode or "intraday").strip().lower()
    if mode not in {"intraday", "scalping"}:
        mode = "intraday"
    config.trading_mode = mode

    # Reset mode-controlled fields to the intraday baseline first so switching
    # back from scalping restores the default behavior deterministically.
    config.strategy.mode_profile = "intraday"
    config.strategy.score_reject_threshold = 66
    config.strategy.pullback_volume_factor = 1.02
    config.strategy.breakout_volume_factor = 1.12
    config.strategy.stop_atr_multiple = 1.15
    config.strategy.tp1_rr = 1.5
    config.strategy.tp2_rr = 2.8
    config.strategy.trailing_trigger_rr = 1.55
    config.strategy.top_candidates_per_cycle = 2

    config.execution.mode_profile = "intraday"
    config.execution.startup_entry_cooldown_sec = 0
    config.execution.partial_fill_enabled = True
    config.execution.tp1_close_ratio = 0.45
    config.execution.trailing_activation_rr = 1.6
    config.execution.quote_exit_enabled = False
    config.execution.quote_take_profit_rr = 0.0
    config.execution.quote_profit_exit_min_bars = 0
    config.execution.quote_stop_loss_rr = 0.0
    config.execution.quote_retrace_trigger_rr = 0.0
    config.execution.quote_retrace_exit_rr = 0.0
    config.execution.stale_exit_min_bars = 5
    config.execution.stale_exit_mfe_floor_rr = 0.28
    config.execution.stale_exit_drawdown_rr = 0.60
    config.execution.stale_exit_time_stop_bars = 10
    config.execution.stale_exit_time_stop_loss_rr = 0.18
    config.execution.stale_exit_mfe_mae_ratio = 0.25
    config.execution.max_holding_bars = 30

    config.risk.max_open_positions = 6
    config.risk.risk_per_trade_max = 0.009
    config.risk.breakeven_after_tp1 = True

    config.leverage.max_leverage = 30
    config.leverage.base_leverage = 7

    config.exchange.kline_interval = "5"
    config.exchange.market_window_bars = 180
    config.exchange.offline_bar_interval_sec = 300

    if mode == "scalping":
        config.strategy.mode_profile = "scalping"
        config.strategy.score_reject_threshold = 42
        config.strategy.pullback_volume_factor = 0.78
        config.strategy.breakout_volume_factor = 0.80
        config.strategy.stop_atr_multiple = 0.75
        config.strategy.tp1_rr = 0.45
        config.strategy.tp2_rr = 0.95
        config.strategy.trailing_trigger_rr = 0.60
        config.strategy.top_candidates_per_cycle = 10

        config.execution.mode_profile = "scalping"
        config.execution.startup_entry_cooldown_sec = 60
        config.execution.partial_fill_enabled = False
        config.execution.tp1_close_ratio = 0.80
        config.execution.trailing_activation_rr = 0.70
        config.execution.quote_exit_enabled = True
        config.execution.quote_take_profit_rr = 0.03
        config.execution.quote_profit_exit_min_bars = 1
        config.execution.quote_stop_loss_rr = 0.10
        config.execution.quote_retrace_trigger_rr = 0.05
        config.execution.quote_retrace_exit_rr = 0.008
        config.execution.stale_exit_min_bars = 2
        config.execution.stale_exit_mfe_floor_rr = 0.12
        config.execution.stale_exit_drawdown_rr = 0.35
        config.execution.stale_exit_time_stop_bars = 4
        config.execution.stale_exit_time_stop_loss_rr = 0.08
        config.execution.stale_exit_mfe_mae_ratio = 0.55
        config.execution.max_holding_bars = 8

        config.risk.max_open_positions = 6
        config.risk.risk_per_trade_max = min(config.risk.risk_per_trade_max, 0.0065)
        config.risk.breakeven_after_tp1 = True

        config.leverage.base_leverage = 30

        config.exchange.kline_interval = "1"
        config.exchange.market_window_bars = 360
        config.exchange.offline_bar_interval_sec = 60
        config.strategy.min_candles_ready = 40
    else:
        config.strategy.min_candles_ready = 60

    return config


def build_engine_config(payload: dict[str, Any]) -> EngineConfig:
    config = EngineConfig()
    if "trading_mode" in payload:
        config.trading_mode = str(payload["trading_mode"])
    if "symbols" in payload:
        config.symbols = list(payload["symbols"])
    if "symbol_groups" in payload:
        config.symbol_groups = dict(payload["symbol_groups"])
    if "risk" in payload:
        config.risk = RiskConfig(**payload["risk"])
    if "strategy" in payload:
        config.strategy = StrategyConfig(**payload["strategy"])
    if "execution" in payload:
        config.execution = ExecutionConfig(**payload["execution"])
    if "leverage" in payload:
        config.leverage = LeverageConfig(**payload["leverage"])
    if "exchange" in payload:
        config.exchange = ExchangeConfig(**payload["exchange"])
    if "autopilot" in payload:
        config.autopilot = AutopilotConfig(**payload["autopilot"])
    if "output_dir" in payload:
        config.output_dir = payload["output_dir"]
    if "decision_log_limit" in payload:
        config.decision_log_limit = payload["decision_log_limit"]
    return apply_trading_mode(config)
