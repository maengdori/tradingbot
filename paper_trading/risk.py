from __future__ import annotations

from collections import defaultdict

from .config import EngineConfig
from .models import PortfolioState, SignalCandidate
from .strategy import PendingRiskContext


class RiskManager:
    def __init__(self, config: EngineConfig) -> None:
        self.config = config

    def trading_allowed(self, portfolio: PortfolioState, atr_ratio: float) -> tuple[bool, str]:
        risk = self.config.risk
        if portfolio.daily_pnl <= -(portfolio.total_balance * risk.daily_max_loss_pct):
            return False, "daily_loss_limit_hit"
        if portfolio.consecutive_losses >= risk.max_consecutive_losses:
            return False, "max_consecutive_losses_hit"
        if len(portfolio.open_positions) >= risk.max_open_positions:
            return False, "max_open_positions_hit"
        if atr_ratio >= risk.abnormal_volatility_atr_ratio:
            return False, "abnormal_volatility"
        return True, "ok"

    def provisional_context(self, portfolio: PortfolioState, atr_ratio: float, regime: str) -> PendingRiskContext:
        base_risk_pct = self.config.risk.risk_per_trade_max
        if atr_ratio > 1.5:
            base_risk_pct = (self.config.risk.risk_per_trade_min + self.config.risk.risk_per_trade_max) / 2
        if regime == "high_volatility":
            base_risk_pct *= self.config.risk.high_volatility_size_factor
        if regime == "event_risk":
            base_risk_pct *= self.config.risk.event_risk_size_factor

        risk_amount = portfolio.total_balance * base_risk_pct
        leverage = self._initial_leverage(atr_ratio, regime)
        # Risk amount is the loss budget, not the whole margin budget.
        # Keep margin allocation small enough that leveraged notional stays within portfolio exposure caps.
        if self.config.trading_mode == "scalping":
            allocated_capital = min(portfolio.cash_balance * 0.025, risk_amount * 1.05)
        else:
            allocated_capital = min(portfolio.cash_balance * 0.08, risk_amount * 2.0)
        return PendingRiskContext(
            risk_per_trade=round(risk_amount, 2),
            leverage=leverage,
            position_size=round(max(allocated_capital, 0.0), 2),
        )

    def validate_candidate(self, candidate: SignalCandidate, portfolio: PortfolioState) -> tuple[bool, str]:
        long_exposure, short_exposure, group_exposure = self.exposure_snapshot(portfolio)
        total_balance = max(portfolio.total_balance, 1.0)
        new_exposure = candidate.position_size * candidate.leverage / total_balance
        group = self.config.symbol_groups.get(candidate.symbol, "other")
        if candidate.side == "LONG":
            long_exposure += new_exposure
        else:
            short_exposure += new_exposure
        group_exposure[group] = group_exposure.get(group, 0.0) + new_exposure

        long_limit = self.config.risk.max_total_long_exposure
        short_limit = self.config.risk.max_total_short_exposure
        group_limit = self.config.risk.max_symbol_group_exposure
        if self.config.trading_mode == "scalping":
            long_limit = 2.4
            short_limit = 2.4
            group_limit = 0.95

        if long_exposure > long_limit:
            return False, "long_exposure_limit"
        if short_exposure > short_limit:
            return False, "short_exposure_limit"
        if group_exposure[group] > group_limit:
            return False, f"group_exposure_limit:{group}"
        return True, "ok"

    def exposure_snapshot(self, portfolio: PortfolioState) -> tuple[float, float, dict[str, float]]:
        long_exposure = 0.0
        short_exposure = 0.0
        group_exposure: dict[str, float] = defaultdict(float)
        total_balance = max(portfolio.total_balance, 1.0)

        for position in portfolio.open_positions:
            exposure_pct = position.notional_value / total_balance
            if position.side == "LONG":
                long_exposure += exposure_pct
            else:
                short_exposure += exposure_pct
            group = self.config.symbol_groups.get(position.symbol, "other")
            group_exposure[group] += exposure_pct
        return long_exposure, short_exposure, dict(group_exposure)

    def apply_dynamic_leverage(self, candidate: SignalCandidate, atr_ratio: float, regime: str) -> int:
        if self.config.trading_mode == "scalping":
            return 30
        leverage = self._initial_leverage(atr_ratio, regime)
        if candidate.score >= self.config.strategy.score_strong_threshold and atr_ratio < 1.05:
            leverage += 2
        elif candidate.score < self.config.strategy.score_reject_threshold + 12:
            leverage -= 1
        if candidate.entry_type == "breakout" and self.config.trading_mode != "scalping":
            leverage -= 1
        if candidate.entry_type == "breakout" and self.config.trading_mode == "scalping" and candidate.score >= 80:
            leverage += 1
        if atr_ratio > 1.1:
            leverage -= 1
        if regime == "high_volatility":
            leverage -= 3
        if regime == "event_risk":
            leverage = min(leverage, 4)

        leverage_cap = 16 if self.config.trading_mode == "scalping" else 10
        if (
            candidate.entry_type == "pullback"
            and candidate.score >= 90
            and atr_ratio < 1.0
            and regime in {"bull_trend", "bear_trend"}
        ):
            leverage_cap = 18 if self.config.trading_mode == "scalping" else 11
        if regime == "event_risk":
            leverage_cap = 4

        return max(
            self.config.leverage.min_leverage,
            min(self.config.leverage.max_leverage, leverage_cap, leverage),
        )

    def _initial_leverage(self, atr_ratio: float, regime: str) -> int:
        if self.config.trading_mode == "scalping":
            return 30
        leverage = self.config.leverage.base_leverage
        if atr_ratio < 0.9:
            leverage += 1
        elif atr_ratio > 1.6:
            leverage -= 3
        elif atr_ratio > 1.35:
            leverage -= 2
        if regime == "high_volatility":
            leverage -= 2
        if regime == "event_risk":
            leverage = 3
        return max(self.config.leverage.min_leverage, min(self.config.leverage.max_leverage, leverage))
