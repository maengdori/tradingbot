from __future__ import annotations

from .models import DataSnapshot, DirectionBias, MarketRegime


class MarketRegimeLayer:
    def classify(self, snapshot: DataSnapshot) -> MarketRegime:
        candle = snapshot.candle
        ind = snapshot.indicators
        ema_gap_pct = abs(ind.ema20 - ind.ema50) / candle.close if candle.close else 0.0

        if not snapshot.valid and "insufficient_candles" not in snapshot.validation_notes:
            return "no_trade"
        if candle.event_flag and ind.atr_ratio > 1.2:
            return "event_risk"
        if ind.atr_ratio >= 1.9:
            return "high_volatility"
        if candle.close > ind.ema20 > ind.ema50 and (ind.htf_bias == "bullish" or ema_gap_pct >= 0.0016):
            return "bull_trend"
        if candle.close < ind.ema20 < ind.ema50 and (ind.htf_bias == "bearish" or ema_gap_pct >= 0.0016):
            return "bear_trend"
        if ema_gap_pct < 0.0022:
            return "range"
        return "no_trade"


class DirectionBiasLayer:
    def decide(self, snapshot: DataSnapshot, regime: MarketRegime) -> DirectionBias:
        candle = snapshot.candle
        ind = snapshot.indicators
        if regime == "event_risk":
            return "blocked"
        if regime == "bull_trend" and candle.close >= ind.ema20:
            return "long_only"
        if regime == "bear_trend" and candle.close <= ind.ema20:
            return "short_only"
        if regime in {"range", "high_volatility"}:
            return "both"
        return "blocked"
