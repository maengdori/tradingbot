from __future__ import annotations

from dataclasses import dataclass

from .config import StrategyConfig
from .models import DataSnapshot, DirectionBias, MarketRegime, SignalCandidate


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


@dataclass(slots=True)
class PendingRiskContext:
    risk_per_trade: float
    leverage: int
    position_size: float


class StrategyLayer:
    def __init__(self, config: StrategyConfig) -> None:
        self.config = config

    def evaluate(
        self,
        snapshot: DataSnapshot,
        regime: MarketRegime,
        bias: DirectionBias,
        risk_context: PendingRiskContext,
    ) -> SignalCandidate | None:
        is_scalping = self.config.mode_profile == "scalping"
        if bias == "blocked":
            if not is_scalping:
                return None
        effective_bias = bias
        if is_scalping and bias == "blocked":
            candle = snapshot.candle
            ind = snapshot.indicators
            if candle.close >= ind.ema20 >= ind.ema50 * 0.9985:
                effective_bias = "long_only"
            elif candle.close <= ind.ema20 <= ind.ema50 * 1.0015:
                effective_bias = "short_only"
            else:
                effective_bias = "both"

        candle = snapshot.candle
        ind = snapshot.indicators
        volume_ratio = candle.volume / ind.avg_volume if ind.avg_volume else 0.0
        breakout_distance = candle.close / ind.ema20 if ind.ema20 else 1.0
        ema_gap_pct = abs(ind.ema20 - ind.ema50) / candle.close if candle.close else 0.0
        candle_range = max(candle.high - candle.low, candle.close * 0.0001)
        candle_range_pct = candle_range / candle.close if candle.close else 0.0
        candle_body_pct = abs(candle.close - candle.open) / candle.close if candle.close else 0.0
        close_location_long = (candle.close - candle.low) / candle_range
        close_location_short = (candle.high - candle.close) / candle_range
        candidates: list[SignalCandidate] = []

        if is_scalping:
            minimum_body = max(candle.close * 0.00003 if candle.close else 0.0, ind.atr * 0.08)
            if (
                candle.high <= candle.low
                or candle_range_pct < 0.00015
                or abs(candle.close - candle.open) < minimum_body
            ):
                return None

        if regime == "bull_trend" and effective_bias in {"long_only", "both"}:
            if (
                candle.low <= ind.ema20 * (1.0008 if is_scalping else 1.001)
                and candle.close > ind.ema20
                and candle.close > candle.open
                and ind.atr_ratio <= (1.30 if is_scalping else 1.08)
                and abs(candle.close - ind.ema20) / candle.close <= (0.0058 if is_scalping else 0.006)
                and candle_body_pct >= (0.0008 if is_scalping else 0.002)
                and close_location_long >= (0.50 if is_scalping else 0.6)
                and volume_ratio >= max(self.config.pullback_volume_factor, 0.82 if is_scalping else 1.08)
            ):
                candidates.append(self._build_candidate(snapshot, regime, effective_bias, "pullback", "LONG", volume_ratio, risk_context))
            if (
                candle.close > ind.ema20 * (1.0022 if is_scalping else 1.006)
                and candle.open > ind.ema20 * (0.9988 if is_scalping else 1.0)
                and ind.atr_ratio <= (1.90 if is_scalping else 1.38)
                and breakout_distance <= (1.0125 if is_scalping else 1.015)
                and ema_gap_pct >= (0.0012 if is_scalping else 0.003)
                and candle_body_pct >= (0.0009 if is_scalping else 0.0025)
                and close_location_long >= (0.56 if is_scalping else 0.7)
                and volume_ratio >= max(self.config.breakout_volume_factor, 0.88 if is_scalping else 1.35)
            ):
                candidates.append(self._build_candidate(snapshot, regime, effective_bias, "breakout", "LONG", volume_ratio, risk_context))

        if regime == "bear_trend" and effective_bias in {"short_only", "both"}:
            if (
                candle.high >= ind.ema20 * (0.9992 if is_scalping else 0.999)
                and candle.close < ind.ema20
                and candle.close < candle.open
                and ind.atr_ratio <= (1.30 if is_scalping else 1.08)
                and abs(candle.close - ind.ema20) / candle.close <= (0.0058 if is_scalping else 0.006)
                and candle_body_pct >= (0.0008 if is_scalping else 0.002)
                and close_location_short >= (0.50 if is_scalping else 0.6)
                and volume_ratio >= max(self.config.pullback_volume_factor, 0.82 if is_scalping else 1.08)
            ):
                candidates.append(self._build_candidate(snapshot, regime, effective_bias, "pullback", "SHORT", volume_ratio, risk_context))
            if (
                candle.close < ind.ema20 * (0.9978 if is_scalping else 0.994)
                and candle.open < ind.ema20 * (1.0012 if is_scalping else 1.0)
                and ind.atr_ratio <= (1.90 if is_scalping else 1.38)
                and breakout_distance >= (0.9875 if is_scalping else 0.985)
                and ema_gap_pct >= (0.0012 if is_scalping else 0.003)
                and candle_body_pct >= (0.0009 if is_scalping else 0.0025)
                and close_location_short >= (0.56 if is_scalping else 0.7)
                and volume_ratio >= max(self.config.breakout_volume_factor, 0.88 if is_scalping else 1.35)
            ):
                candidates.append(self._build_candidate(snapshot, regime, effective_bias, "breakout", "SHORT", volume_ratio, risk_context))

        if is_scalping and regime in {"range", "high_volatility", "no_trade"} and effective_bias in {"both", "long_only", "short_only"}:
            micro_trend_up = (
                candle.close >= ind.ema20 * 0.9996
                and ind.ema20 >= ind.ema50 * 0.9985
            )
            micro_trend_down = (
                candle.close <= ind.ema20 * 1.0004
                and ind.ema20 <= ind.ema50 * 1.0015
            )

            if (
                effective_bias in {"both", "long_only"}
                and
                micro_trend_up
                and candle.close > candle.open
                and candle.close > ind.ema20 * 1.00015
                and breakout_distance <= 1.016
                and candle_body_pct >= 0.00025
                and close_location_long >= 0.46
                and volume_ratio >= max(self.config.breakout_volume_factor, 0.62)
            ):
                candidates.append(self._build_candidate(snapshot, regime, effective_bias, "breakout", "LONG", volume_ratio, risk_context))

            if (
                effective_bias in {"both", "short_only"}
                and
                micro_trend_down
                and candle.close < candle.open
                and candle.close < ind.ema20 * 0.99985
                and breakout_distance >= 0.984
                and candle_body_pct >= 0.00025
                and close_location_short >= 0.46
                and volume_ratio >= max(self.config.breakout_volume_factor, 0.62)
            ):
                candidates.append(self._build_candidate(snapshot, regime, effective_bias, "breakout", "SHORT", volume_ratio, risk_context))

            if (
                effective_bias in {"both", "long_only"}
                and
                micro_trend_up
                and candle.low <= ind.ema20 * 1.0012
                and candle.close >= ind.ema20
                and candle.close > candle.open
                and candle_body_pct >= 0.0002
                and close_location_long >= 0.44
                and volume_ratio >= max(self.config.pullback_volume_factor, 0.58)
            ):
                candidates.append(self._build_candidate(snapshot, regime, effective_bias, "pullback", "LONG", volume_ratio, risk_context))

            if (
                effective_bias in {"both", "short_only"}
                and
                micro_trend_down
                and candle.high >= ind.ema20 * 0.9988
                and candle.close <= ind.ema20
                and candle.close < candle.open
                and candle_body_pct >= 0.0002
                and close_location_short >= 0.44
                and volume_ratio >= max(self.config.pullback_volume_factor, 0.58)
            ):
                candidates.append(self._build_candidate(snapshot, regime, effective_bias, "pullback", "SHORT", volume_ratio, risk_context))

        if not candidates:
            return None
        return max(candidates, key=lambda item: item.score)

    def _build_candidate(
        self,
        snapshot: DataSnapshot,
        regime: MarketRegime,
        bias: DirectionBias,
        entry_type: str,
        side: str,
        volume_ratio: float,
        risk_context: PendingRiskContext,
    ) -> SignalCandidate:
        candle = snapshot.candle
        ind = snapshot.indicators
        entry_price = self._reference_entry_price(entry_type, side, candle.open, candle.close, ind.ema20)

        market_alignment = self._score_market_alignment(regime, bias, side, ind.htf_bias)
        trend_strength = self._score_trend_strength(candle.close, ind.ema20, ind.ema50, ind.atr_ratio)
        entry_timing = self._score_entry_timing(entry_type, entry_price, ind.ema20, side)
        volume_confirmation = min(20, int(volume_ratio * 12))
        risk_structure = self._score_risk_structure(entry_price, ind.atr, regime)
        score = min(100, market_alignment + trend_strength + entry_timing + volume_confirmation + risk_structure)

        risk_distance = max(ind.atr * self.config.stop_atr_multiple, entry_price * 0.0025)
        if side == "LONG":
            stop_loss = entry_price - risk_distance
            tp1 = entry_price + risk_distance * self.config.tp1_rr
            tp2 = entry_price + risk_distance * self.config.tp2_rr
        else:
            stop_loss = entry_price + risk_distance
            tp1 = entry_price - risk_distance * self.config.tp1_rr
            tp2 = entry_price - risk_distance * self.config.tp2_rr

        reasons = [
            f"mode={self.config.mode_profile}",
            f"regime={regime}",
            f"bias={bias}",
            f"entry_type={entry_type}",
            f"price_vs_ema20={candle.close / ind.ema20:.4f}",
            f"entry_vs_ema20={entry_price / ind.ema20:.4f}",
            f"volume_ratio={volume_ratio:.2f}",
            f"atr_ratio={ind.atr_ratio:.2f}",
        ]
        candle_range_pct = abs(candle.high - candle.low) / candle.close if candle.close else 0.0
        candle_body_pct = abs(candle.close - candle.open) / candle.close if candle.close else 0.0
        context = {
            "entry_price": _round_price(entry_price),
            "close": _round_price(candle.close),
            "open": _round_price(candle.open),
            "high": _round_price(candle.high),
            "low": _round_price(candle.low),
            "ema20": _round_price(ind.ema20),
            "ema50": _round_price(ind.ema50),
            "atr": _round_price(ind.atr),
            "atr_ratio": round(ind.atr_ratio, 4),
            "volume": round(candle.volume, 2),
            "avg_volume": round(ind.avg_volume, 2),
            "volume_ratio": round(volume_ratio, 4),
            "htf_bias": ind.htf_bias,
            "market_alignment": market_alignment,
            "trend_strength": trend_strength,
            "entry_timing": entry_timing,
            "volume_confirmation": volume_confirmation,
            "risk_structure": risk_structure,
            "candle_range_pct": round(candle_range_pct * 100, 4),
            "candle_body_pct": round(candle_body_pct * 100, 4),
            "distance_to_ema20_pct": round(abs(candle.close - ind.ema20) / candle.close * 100, 4) if candle.close else 0.0,
            "ema_gap_pct": round(abs(ind.ema20 - ind.ema50) / candle.close * 100, 4) if candle.close else 0.0,
            "entry_distance_to_ema20_pct": round(abs(entry_price - ind.ema20) / entry_price * 100, 4) if entry_price else 0.0,
        }

        return SignalCandidate(
            symbol=candle.symbol,
            timestamp=candle.timestamp,
            regime=regime,
            direction_bias=bias,
            entry_type=entry_type,  # type: ignore[arg-type]
            side=side,  # type: ignore[arg-type]
            score=score,
            entry_reason=reasons,
            entry_price=entry_price,
            stop_loss=stop_loss,
            take_profit_1=tp1,
            take_profit_2=tp2,
            risk_per_trade=risk_context.risk_per_trade,
            leverage=risk_context.leverage,
            position_size=risk_context.position_size,
            market_alignment=market_alignment,
            trend_strength=trend_strength,
            entry_timing=entry_timing,
            volume_confirmation=volume_confirmation,
            risk_structure=risk_structure,
            context=context,
        )

    def _reference_entry_price(self, entry_type: str, side: str, open_price: float, close_price: float, ema20: float) -> float:
        is_scalping = self.config.mode_profile == "scalping"
        if entry_type == "breakout":
            if side == "LONG":
                trigger = ema20 * (1.003 if is_scalping else 1.006)
                overshoot = max(0.0, close_price - trigger)
                return _round_price(min(close_price, trigger + overshoot * (0.1 if is_scalping else 0.25)))
            trigger = ema20 * (0.997 if is_scalping else 0.994)
            overshoot = max(0.0, trigger - close_price)
            return _round_price(max(close_price, trigger - overshoot * (0.1 if is_scalping else 0.25)))

        if side == "LONG":
            reclaim = ema20 * (1.0002 if is_scalping else 1.0005)
            body_probe = open_price + (close_price - open_price) * (0.2 if is_scalping else 0.35)
            return _round_price(min(close_price, max(reclaim, body_probe)))

        reclaim = ema20 * (0.9998 if is_scalping else 0.9995)
        body_probe = open_price - (open_price - close_price) * (0.2 if is_scalping else 0.35)
        return _round_price(max(close_price, min(reclaim, body_probe)))

    def _score_market_alignment(self, regime: str, bias: str, side: str, htf_bias: str) -> int:
        score = 0
        if regime == "bull_trend" and side == "LONG":
            score += 20
        if regime == "bear_trend" and side == "SHORT":
            score += 20
        if bias in {"long_only", "short_only"}:
            score += 6
        if (side == "LONG" and htf_bias == "bullish") or (side == "SHORT" and htf_bias == "bearish"):
            score += 4
        return min(30, score)

    def _score_trend_strength(self, close: float, ema20: float, ema50: float, atr_ratio: float) -> int:
        ema_gap = abs(ema20 - ema50) / close if close else 0.0
        score = int(min(15, ema_gap * 2500))
        if atr_ratio < 1.8:
            score += 5
        return min(20, score)

    def _score_entry_timing(self, entry_type: str, close: float, ema20: float, side: str) -> int:
        is_scalping = self.config.mode_profile == "scalping"
        distance = abs(close - ema20) / close if close else 0.0
        proximity_bonus = max(0, int((18 if is_scalping else 16) - distance * (520 if is_scalping else 400)))
        if entry_type == "breakout":
            proximity_bonus = max(9 if is_scalping else 8, proximity_bonus - (1 if is_scalping else 3))
        if entry_type == "reversal":
            proximity_bonus = max(6, proximity_bonus - 2)
        if side == "SHORT":
            proximity_bonus += 1
        return min(20, proximity_bonus)

    def _score_risk_structure(self, close: float, atr_value: float, regime: str) -> int:
        atr_pct = atr_value / close if close else 0.0
        score = 15
        if atr_pct > 0.018:
            score -= 6
        if regime == "high_volatility":
            score -= 4
        return max(4, min(10 + score // 2, 10))
