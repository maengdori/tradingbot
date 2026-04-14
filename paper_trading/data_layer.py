from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from .indicators import atr, ema, rolling_average
from .models import Candle, DataSnapshot, IndicatorSnapshot


@dataclass(slots=True)
class SymbolBuffer:
    candles: list[Candle] = field(default_factory=list)


class DataLayer:
    def __init__(self, min_ready_candles: int, expected_interval_minutes: int = 5) -> None:
        self.min_ready_candles = min_ready_candles
        self.expected_interval_minutes = max(1, expected_interval_minutes)
        self.buffers: dict[str, SymbolBuffer] = defaultdict(SymbolBuffer)

    def ingest(self, candle: Candle) -> DataSnapshot:
        buffer = self.buffers[candle.symbol]
        notes: list[str] = []
        valid = True

        if buffer.candles:
            previous = buffer.candles[-1]
            if candle.timestamp == previous.timestamp:
                # Live polling can occasionally re-deliver the latest closed bar.
                # Replace in-place instead of poisoning the symbol with invalid data.
                buffer.candles[-1] = candle
                notes.append("duplicate_timestamp_replaced")
            else:
                buffer.candles.append(candle)
        else:
            buffer.candles.append(candle)

        if candle.high < candle.low:
            valid = False
            notes.append("invalid_ohlc")
        if candle.volume <= 0:
            valid = False
            notes.append("non_positive_volume")
        if len(buffer.candles) >= 2:
            previous = buffer.candles[-2]
            if candle.timestamp <= previous.timestamp:
                valid = False
                notes.append("out_of_order_timestamp")
            gap_minutes = (candle.timestamp - previous.timestamp).total_seconds() / 60
            if gap_minutes > max(self.expected_interval_minutes * 2, self.expected_interval_minutes + 1):
                notes.append("delayed_data_gap")

        closes = [item.close for item in buffer.candles]
        highs = [item.high for item in buffer.candles]
        lows = [item.low for item in buffer.candles]
        volumes = [item.volume for item in buffer.candles]

        indicator_snapshot = IndicatorSnapshot(
            symbol=candle.symbol,
            timestamp=candle.timestamp,
            ema20=ema(closes[-50:], 20),
            ema50=ema(closes[-80:], 50),
            atr=atr(highs[-30:], lows[-30:], closes[-30:], 14),
            atr_ratio=0.0,
            avg_volume=rolling_average(volumes, 20),
            htf_bias=self._higher_timeframe_bias(closes),
        )
        baseline_atr = atr(highs[-60:], lows[-60:], closes[-60:], 30)
        indicator_snapshot.atr_ratio = (
            indicator_snapshot.atr / baseline_atr if baseline_atr > 0 else 0.0
        )

        if len(buffer.candles) < self.min_ready_candles:
            valid = False
            notes.append("insufficient_candles")

        return DataSnapshot(
            candle=candle,
            indicators=indicator_snapshot,
            valid=valid,
            validation_notes=notes,
        )

    def _higher_timeframe_bias(self, closes: list[float]) -> str:
        if len(closes) < 36:
            return "neutral"
        anchor = closes[-36]
        recent = closes[-1]
        move_pct = (recent - anchor) / anchor if anchor else 0.0
        bullish_threshold = 0.006 if self.expected_interval_minutes == 1 else 0.02
        bearish_threshold = -bullish_threshold
        if move_pct > bullish_threshold:
            return "bullish"
        if move_pct < bearish_threshold:
            return "bearish"
        return "neutral"
