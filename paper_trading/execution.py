from __future__ import annotations

from datetime import datetime

from .config import ExecutionConfig
from .models import Position, SignalCandidate, TradeLog


def _price_digits(price: float) -> int:
    if price >= 1000:
        return 2
    if price >= 100:
        return 3
    if price >= 1:
        return 4
    if price >= 0.1:
        return 5
    if price >= 0.01:
        return 6
    if price >= 0.001:
        return 7
    if price >= 0.0001:
        return 8
    return 10


def _round_price(price: float) -> float:
    return round(price, _price_digits(abs(price)))


class PaperExecutionLayer:
    def __init__(self, config: ExecutionConfig) -> None:
        self.config = config

    def execute_entry(self, candidate: SignalCandidate, atr_ratio: float) -> Position:
        slippage_bps = self.config.high_vol_slippage_bps if atr_ratio > 1.6 else self.config.base_slippage_bps
        slippage_multiplier = 1 + slippage_bps / 10000 if candidate.side == "LONG" else 1 - slippage_bps / 10000
        fill_price = _round_price(candidate.entry_price * slippage_multiplier)

        fill_ratio = 1.0
        status = "OPEN"
        if self.config.partial_fill_enabled and candidate.score < 75:
            fill_ratio = self.config.partial_fill_ratio
            status = "PARTIALLY_CLOSED"

        allocated_capital = round(candidate.position_size * fill_ratio, 2)
        notional_value = round(allocated_capital * candidate.leverage, 2)
        quantity = round(notional_value / fill_price, 6) if fill_price else 0.0

        return Position(
            symbol=candidate.symbol,
            side=candidate.side,
            entry_price=fill_price,
            average_entry_price=fill_price,
            entry_time=candidate.timestamp.isoformat(),
            market_state=candidate.regime,
            entry_type=candidate.entry_type,
            entry_reason=candidate.entry_reason,
            score=candidate.score,
            stop_loss=_round_price(candidate.stop_loss),
            take_profit_1=_round_price(candidate.take_profit_1),
            take_profit_2=_round_price(candidate.take_profit_2),
            leverage=candidate.leverage,
            position_size=quantity,
            risk_per_trade=candidate.risk_per_trade,
            status=status,  # type: ignore[arg-type]
            allocated_capital=allocated_capital,
            notional_value=notional_value,
            entry_context=candidate.context,
            latest_context=candidate.context.copy(),
            initial_position_size=quantity,
            initial_allocated_capital=allocated_capital,
            max_price_seen=fill_price,
            min_price_seen=fill_price,
        )

    def update_position(self, position: Position, high: float, low: float, close: float, context: dict | None = None) -> dict | None:
        position.bars_held += 1
        position.max_price_seen = max(position.max_price_seen, high)
        position.min_price_seen = min(position.min_price_seen, low)
        if context:
            position.latest_context = context

        if position.side == "LONG":
            position.unrealized_pnl = round((close - position.average_entry_price) * position.position_size, 2)
            position.mfe = max(position.mfe, round((position.max_price_seen - position.average_entry_price) * position.position_size, 2))
            position.mae = min(position.mae, round((position.min_price_seen - position.average_entry_price) * position.position_size, 2))
            if self._should_force_stale_exit(position):
                return {"action": "close", "reason": "risk_exit", "price": close}
            if not position.tp1_hit and high >= position.take_profit_1:
                return {"action": "partial_tp1", "reason": "take_profit", "price": position.take_profit_1}
            if low <= position.stop_loss:
                return {"action": "close", "reason": "stop_loss", "price": position.stop_loss}
            if high >= position.take_profit_2:
                return {"action": "close", "reason": "take_profit", "price": position.take_profit_2}
            if position.mfe >= position.risk_per_trade * self.config.trailing_activation_rr and close < position.take_profit_1:
                return {"action": "close", "reason": "trailing", "price": close}
        else:
            position.unrealized_pnl = round((position.average_entry_price - close) * position.position_size, 2)
            position.mfe = max(position.mfe, round((position.average_entry_price - position.min_price_seen) * position.position_size, 2))
            position.mae = min(position.mae, round((position.average_entry_price - position.max_price_seen) * position.position_size, 2))
            if self._should_force_stale_exit(position):
                return {"action": "close", "reason": "risk_exit", "price": close}
            if not position.tp1_hit and low <= position.take_profit_1:
                return {"action": "partial_tp1", "reason": "take_profit", "price": position.take_profit_1}
            if high >= position.stop_loss:
                return {"action": "close", "reason": "stop_loss", "price": position.stop_loss}
            if low <= position.take_profit_2:
                return {"action": "close", "reason": "take_profit", "price": position.take_profit_2}
            if position.mfe >= position.risk_per_trade * self.config.trailing_activation_rr and close > position.take_profit_1:
                return {"action": "close", "reason": "trailing", "price": close}
        return None

    def update_position_from_quote(self, position: Position, price: float, context: dict | None = None) -> dict | None:
        if price <= 0:
            return None
        position.max_price_seen = max(position.max_price_seen, price)
        position.min_price_seen = min(position.min_price_seen, price)
        if context:
            position.latest_context = context

        if position.side == "LONG":
            position.unrealized_pnl = round((price - position.average_entry_price) * position.position_size, 2)
            position.mfe = max(position.mfe, round((position.max_price_seen - position.average_entry_price) * position.position_size, 2))
            position.mae = min(position.mae, round((position.min_price_seen - position.average_entry_price) * position.position_size, 2))
            if price <= position.stop_loss:
                return {"action": "close", "reason": "stop_loss", "price": price}
            quote_action = self._quote_scalping_exit(position, price)
            if quote_action:
                return quote_action
        else:
            position.unrealized_pnl = round((position.average_entry_price - price) * position.position_size, 2)
            position.mfe = max(position.mfe, round((position.average_entry_price - position.min_price_seen) * position.position_size, 2))
            position.mae = min(position.mae, round((position.average_entry_price - position.max_price_seen) * position.position_size, 2))
            if price >= position.stop_loss:
                return {"action": "close", "reason": "stop_loss", "price": price}
            quote_action = self._quote_scalping_exit(position, price)
            if quote_action:
                return quote_action
        return None

    def _quote_scalping_exit(self, position: Position, price: float) -> dict | None:
        if not self.config.quote_exit_enabled or self.config.mode_profile != "scalping":
            return None

        quick_take_profit = position.risk_per_trade * self.config.quote_take_profit_rr
        quick_stop_loss = position.risk_per_trade * self.config.quote_stop_loss_rr
        retrace_trigger = position.risk_per_trade * self.config.quote_retrace_trigger_rr
        retrace_exit = position.risk_per_trade * self.config.quote_retrace_exit_rr
        profit_exit_ready = position.bars_held >= self.config.quote_profit_exit_min_bars

        if profit_exit_ready and position.unrealized_pnl >= quick_take_profit:
            return {"action": "close", "reason": "take_profit", "price": price}
        if position.unrealized_pnl <= -quick_stop_loss:
            return {"action": "close", "reason": "stop_loss", "price": price}
        if profit_exit_ready and position.mfe >= retrace_trigger and position.unrealized_pnl <= retrace_exit:
            return {"action": "close", "reason": "trailing", "price": price}
        return None

    def _should_force_stale_exit(self, position: Position) -> bool:
        if position.tp1_hit:
            return False
        if position.bars_held < self.config.stale_exit_min_bars:
            return False

        stalled_progress = position.mfe <= position.risk_per_trade * self.config.stale_exit_mfe_floor_rr
        weak_excursion = position.mfe <= abs(position.mae) * self.config.stale_exit_mfe_mae_ratio
        equity_draw = position.unrealized_pnl <= -(position.risk_per_trade * self.config.stale_exit_drawdown_rr)
        time_stop = (
            position.bars_held >= self.config.stale_exit_time_stop_bars
            and position.unrealized_pnl <= -(position.risk_per_trade * self.config.stale_exit_time_stop_loss_rr)
        )
        hard_timeout = position.bars_held >= self.config.max_holding_bars and position.unrealized_pnl <= position.risk_per_trade * 0.12

        return (stalled_progress and equity_draw) or (weak_excursion and time_stop) or hard_timeout

    def partial_take_profit(self, position: Position, price: float, close_ratio: float) -> float:
        close_size = round(position.position_size * close_ratio, 6)
        if close_size <= 0:
            return 0.0
        if position.side == "LONG":
            realized = round((price - position.average_entry_price) * close_size, 2)
        else:
            realized = round((position.average_entry_price - price) * close_size, 2)
        remaining_ratio = 1 - close_ratio
        position.position_size = round(max(position.position_size - close_size, 0.0), 6)
        position.notional_value = round(position.notional_value * remaining_ratio, 2)
        position.allocated_capital = round(position.allocated_capital * remaining_ratio, 2)
        position.realized_pnl = round(position.realized_pnl + realized, 2)
        position.tp1_hit = True
        position.status = "PARTIALLY_CLOSED"
        return realized

    def close_position(
        self,
        position: Position,
        exit_price: float,
        exit_reason: str,
        exit_time: datetime,
        equity_before_close: float,
        exit_context: dict | None = None,
    ) -> TradeLog:
        if position.side == "LONG":
            pnl = round((exit_price - position.average_entry_price) * position.position_size, 2)
        else:
            pnl = round((position.average_entry_price - exit_price) * position.position_size, 2)
        pnl = round(pnl + position.realized_pnl, 2)
        position.realized_pnl = pnl
        position.unrealized_pnl = 0.0
        position.status = "CLOSED"

        return TradeLog(
            symbol=position.symbol,
            side=position.side,
            entry_time=position.entry_time,
            exit_time=exit_time.isoformat(),
            entry_price=position.entry_price,
            exit_price=_round_price(exit_price),
            score=position.score,
            leverage=position.leverage,
            market_state=position.market_state,
            entry_type=position.entry_type,
            entry_reason=position.entry_reason,
            exit_reason=exit_reason,  # type: ignore[arg-type]
            pnl=pnl,
            pnl_pct_on_equity=round((pnl / equity_before_close) * 100, 4) if equity_before_close else 0.0,
            mfe=position.mfe,
            mae=position.mae,
            allocated_capital=round(position.initial_allocated_capital or position.allocated_capital, 2),
            pnl_pct_on_margin=round(
                (pnl / (position.initial_allocated_capital or position.allocated_capital)) * 100,
                4,
            ) if (position.initial_allocated_capital or position.allocated_capital) else 0.0,
            entry_context=position.entry_context,
            exit_context=exit_context or position.latest_context,
            loss_analysis=self._build_loss_analysis(position, exit_reason, pnl, exit_context or position.latest_context),
            win_analysis=self._build_win_analysis(position, exit_reason, pnl, exit_context or position.latest_context),
            signal_quality=self._build_signal_quality(position, exit_reason, pnl, exit_context or position.latest_context),
        )

    def _build_loss_analysis(self, position: Position, exit_reason: str, pnl: float, exit_context: dict) -> dict:
        tags: list[str] = []
        is_loss = pnl < 0
        if exit_reason == "stop_loss" and is_loss:
            tags.append("stopped_out")
        if exit_reason == "trend_reversal" and is_loss:
            tags.append("trend_flip")
        if exit_reason == "risk_exit" and is_loss:
            tags.append("risk_forced_exit")
        volume_ratio = float(exit_context.get("volume_ratio", 0.0) or 0.0)
        atr_ratio = float(exit_context.get("atr_ratio", 0.0) or 0.0)
        distance_to_ema20_pct = float(exit_context.get("distance_to_ema20_pct", 0.0) or 0.0)
        if is_loss and volume_ratio < 1.2:
            tags.append("weak_volume_confirmation")
        if is_loss and atr_ratio > 1.6:
            tags.append("elevated_volatility")
        if is_loss and distance_to_ema20_pct > 1.0:
            tags.append("late_entry_extension")
        if is_loss and position.mfe <= abs(position.mae) * 0.25:
            tags.append("no_positive_excursion")
        if is_loss and position.tp1_hit and pnl <= 0:
            tags.append("gave_back_tp_progress")
        return {
            "is_loss": is_loss,
            "primary_cause": tags[0] if tags else ("profitable_exit" if pnl > 0 else "flat_exit"),
            "tags": tags,
            "tp1_hit": position.tp1_hit,
            "mfe_to_mae_ratio": round(position.mfe / abs(position.mae), 4) if position.mae else None,
        }

    def _build_win_analysis(self, position: Position, exit_reason: str, pnl: float, exit_context: dict) -> dict:
        tags: list[str] = []
        is_win = pnl > 0
        if not is_win:
            return {
                "is_win": False,
                "primary_cause": "not_profitable",
                "tags": [],
                "tp1_hit": position.tp1_hit,
                "mfe_capture_ratio": None,
            }

        volume_ratio = float(exit_context.get("volume_ratio", 0.0) or 0.0)
        atr_ratio = float(exit_context.get("atr_ratio", 0.0) or 0.0)
        momentum = float(exit_context.get("short_term_momentum_pct", 0.0) or 0.0)
        distance_to_ema20_pct = float(exit_context.get("distance_to_ema20_pct", 0.0) or 0.0)
        entry_volume_ratio = float(position.entry_context.get("volume_ratio", 0.0) or 0.0)
        entry_ema_gap_pct = float(position.entry_context.get("ema_gap_pct", 0.0) or 0.0)

        if exit_reason == "take_profit":
            tags.append("target_respected")
        if position.tp1_hit:
            tags.append("scaled_cleanly")
        if entry_volume_ratio >= 1.35 or volume_ratio >= 1.35:
            tags.append("strong_volume_followthrough")
        if atr_ratio <= 1.35:
            tags.append("contained_volatility")
        if distance_to_ema20_pct <= 0.6:
            tags.append("timely_entry")
        if entry_ema_gap_pct >= 0.35:
            tags.append("trend_structure_confirmation")
        if (position.side == "LONG" and momentum > 0) or (position.side == "SHORT" and momentum < 0):
            tags.append("momentum_followthrough")

        return {
            "is_win": True,
            "primary_cause": tags[0] if tags else "profitable_exit",
            "tags": tags,
            "tp1_hit": position.tp1_hit,
            "mfe_capture_ratio": round(pnl / position.mfe, 4) if position.mfe > 0 else None,
        }

    def _build_signal_quality(self, position: Position, exit_reason: str, pnl: float, exit_context: dict) -> dict:
        entry_volume_ratio = float(position.entry_context.get("volume_ratio", 0.0) or 0.0)
        atr_ratio = float(exit_context.get("atr_ratio", position.entry_context.get("atr_ratio", 0.0)) or 0.0)
        distance_to_ema20_pct = float(position.entry_context.get("distance_to_ema20_pct", 0.0) or 0.0)
        mfe_to_mae_ratio = round(position.mfe / abs(position.mae), 4) if position.mae else None

        fake_score = 0
        real_score = 0

        if pnl < 0:
            fake_score += 2
        if exit_reason == "stop_loss":
            fake_score += 2
        if entry_volume_ratio < 1.2:
            fake_score += 1
        if distance_to_ema20_pct > 1.0:
            fake_score += 1
        if position.mfe <= abs(position.mae) * 0.25:
            fake_score += 2
        if atr_ratio > 1.6:
            fake_score += 1

        if pnl > 0:
            real_score += 2
        if exit_reason == "take_profit":
            real_score += 2
        if entry_volume_ratio >= 1.3:
            real_score += 1
        if distance_to_ema20_pct <= 0.6:
            real_score += 1
        if position.tp1_hit:
            real_score += 1
        if position.mfe > abs(position.mae):
            real_score += 1

        label = "neutral_signal"
        if fake_score >= real_score + 2:
            label = "fake_signal"
        elif real_score >= fake_score + 2:
            label = "real_signal"

        return {
            "label": label,
            "fake_score": fake_score,
            "real_score": real_score,
            "mfe_to_mae_ratio": mfe_to_mae_ratio,
        }
