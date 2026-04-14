from __future__ import annotations

from datetime import datetime, timedelta
from random import Random

from .models import Candle


def generate_sample_market(
    symbol: str,
    start_price: float,
    start_time: datetime,
    bars: int,
    interval_minutes: int = 5,
) -> list[Candle]:
    seed = sum(ord(char) for char in symbol) + int(start_price)
    rng = Random(seed)
    candles: list[Candle] = []
    price = start_price
    drift = 0.0007 if symbol in {"BTCUSDT", "ETHUSDT", "SOLUSDT"} else 0.0003

    for index in range(bars):
        timestamp = start_time + timedelta(minutes=interval_minutes * index)
        regime_cycle = (index // 36) % 5
        if regime_cycle == 0:
            drift_factor = drift
            vol = 0.004
        elif regime_cycle == 1:
            drift_factor = -drift * 1.1
            vol = 0.005
        elif regime_cycle == 2:
            drift_factor = 0.0
            vol = 0.003
        elif regime_cycle == 3:
            drift_factor = drift * 0.2
            vol = 0.009
        else:
            drift_factor = 0.0
            vol = 0.010

        shock = rng.uniform(-vol, vol)
        open_price = price
        close_price = max(0.1, price * (1 + drift_factor + shock))
        high_price = max(open_price, close_price) * (1 + rng.uniform(0.0005, vol))
        low_price = min(open_price, close_price) * (1 - rng.uniform(0.0005, vol))
        volume = 1_000_000 * (1 + abs(shock) * 60 + rng.uniform(0.1, 0.8))
        event_flag = regime_cycle == 4 and index % 12 == 0

        candles.append(
            Candle(
                symbol=symbol,
                timestamp=timestamp,
                open=round(open_price, 4),
                high=round(high_price, 4),
                low=round(low_price, 4),
                close=round(close_price, 4),
                volume=round(volume, 2),
                event_flag=event_flag,
            )
        )
        price = close_price
    return candles
