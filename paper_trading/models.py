from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Literal

MarketRegime = Literal["bull_trend", "bear_trend", "range", "high_volatility", "event_risk", "no_trade"]
DirectionBias = Literal["long_only", "short_only", "both", "blocked"]
TradeSide = Literal["LONG", "SHORT"]
PositionStatus = Literal["OPEN", "PARTIALLY_CLOSED", "CLOSED"]
EntryType = Literal["pullback", "breakout", "reversal"]
ExitReason = Literal["stop_loss", "take_profit", "trailing", "trend_reversal", "risk_exit", "manual_exit"]
SystemState = Literal["RUNNING", "RISK_STOP", "ERROR", "NO_TRADE"]


@dataclass(slots=True)
class Candle:
    symbol: str
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float
    event_flag: bool = False


@dataclass(slots=True)
class IndicatorSnapshot:
    symbol: str
    timestamp: datetime
    ema20: float
    ema50: float
    atr: float
    atr_ratio: float
    avg_volume: float
    htf_bias: str


@dataclass(slots=True)
class DataSnapshot:
    candle: Candle
    indicators: IndicatorSnapshot
    valid: bool
    validation_notes: list[str] = field(default_factory=list)


@dataclass(slots=True)
class SignalCandidate:
    symbol: str
    timestamp: datetime
    regime: MarketRegime
    direction_bias: DirectionBias
    entry_type: EntryType
    side: TradeSide
    score: int
    entry_reason: list[str]
    entry_price: float
    stop_loss: float
    take_profit_1: float
    take_profit_2: float
    risk_per_trade: float
    leverage: int
    position_size: float
    market_alignment: int
    trend_strength: int
    entry_timing: int
    volume_confirmation: int
    risk_structure: int
    context: dict = field(default_factory=dict)


@dataclass(slots=True)
class Position:
    symbol: str
    side: TradeSide
    entry_price: float
    average_entry_price: float
    entry_time: str
    market_state: MarketRegime
    entry_type: EntryType
    entry_reason: list[str]
    score: int
    stop_loss: float
    take_profit_1: float
    take_profit_2: float
    leverage: int
    position_size: float
    risk_per_trade: float
    status: PositionStatus
    allocated_capital: float
    notional_value: float
    entry_context: dict = field(default_factory=dict)
    latest_context: dict = field(default_factory=dict)
    initial_position_size: float = 0.0
    initial_allocated_capital: float = 0.0
    tp1_hit: bool = False
    unrealized_pnl: float = 0.0
    realized_pnl: float = 0.0
    mfe: float = 0.0
    mae: float = 0.0
    max_price_seen: float = 0.0
    min_price_seen: float = 0.0
    bars_held: int = 0

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(slots=True)
class TradeLog:
    symbol: str
    side: TradeSide
    entry_time: str
    exit_time: str
    entry_price: float
    exit_price: float
    score: int
    leverage: int
    market_state: MarketRegime
    entry_type: EntryType
    entry_reason: list[str]
    exit_reason: ExitReason
    pnl: float
    pnl_pct_on_equity: float
    mfe: float
    mae: float
    allocated_capital: float = 0.0
    pnl_pct_on_margin: float = 0.0
    entry_context: dict = field(default_factory=dict)
    exit_context: dict = field(default_factory=dict)
    loss_analysis: dict = field(default_factory=dict)
    win_analysis: dict = field(default_factory=dict)
    signal_quality: dict = field(default_factory=dict)


@dataclass(slots=True)
class EventLog:
    timestamp: str
    level: str
    category: str
    symbol: str | None
    message: str
    context: dict = field(default_factory=dict)


@dataclass(slots=True)
class DecisionLog:
    timestamp: str
    symbol: str
    regime: MarketRegime
    direction_bias: DirectionBias
    action: str
    score: int | None
    reason: str
    context: dict = field(default_factory=dict)


@dataclass(slots=True)
class PortfolioState:
    timestamp: str
    total_balance: float
    cash_balance: float
    unrealized_pnl: float
    realized_pnl: float
    daily_pnl: float
    open_positions: list[Position]
    closed_trades: list[TradeLog]
    system_state: SystemState
    market_state: MarketRegime
    candidate_rankings: list[dict]
    consecutive_losses: int = 0
    last_processed_day: str = ""
    total_trades_executed: int = 0

    def to_dict(self) -> dict:
        return {
            "timestamp": self.timestamp,
            "total_balance": self.total_balance,
            "cash_balance": self.cash_balance,
            "unrealized_pnl": self.unrealized_pnl,
            "realized_pnl": self.realized_pnl,
            "daily_pnl": self.daily_pnl,
            "open_positions": [position.to_dict() for position in self.open_positions],
            "closed_trades": [asdict(trade) for trade in self.closed_trades],
            "system_state": self.system_state,
            "market_state": self.market_state,
            "candidate_rankings": self.candidate_rankings,
            "consecutive_losses": self.consecutive_losses,
            "last_processed_day": self.last_processed_day,
            "total_trades_executed": self.total_trades_executed,
        }
