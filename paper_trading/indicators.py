from __future__ import annotations

from collections import deque


def ema(values: list[float], period: int) -> float:
    if not values:
        return 0.0
    multiplier = 2 / (period + 1)
    current = values[0]
    for value in values[1:]:
        current = (value - current) * multiplier + current
    return current


def true_range(current_high: float, current_low: float, previous_close: float) -> float:
    return max(
        current_high - current_low,
        abs(current_high - previous_close),
        abs(current_low - previous_close),
    )


def atr(highs: list[float], lows: list[float], closes: list[float], period: int = 14) -> float:
    if len(closes) < max(period + 1, 2):
        return 0.0
    ranges = deque(maxlen=period)
    for idx in range(1, len(closes)):
        ranges.append(true_range(highs[idx], lows[idx], closes[idx - 1]))
    if not ranges:
        return 0.0
    return sum(ranges) / len(ranges)


def rolling_average(values: list[float], period: int) -> float:
    if not values:
        return 0.0
    window = values[-period:] if len(values) >= period else values
    return sum(window) / len(window)
