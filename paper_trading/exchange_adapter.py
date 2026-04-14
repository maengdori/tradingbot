from __future__ import annotations

import json
import socket
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from random import Random
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .config import ExchangeConfig
from .models import Candle
from .sample_data import generate_sample_market


class BybitFuturesAdapter:
    _network_blocked_until: float = 0.0

    def __init__(self, config: ExchangeConfig) -> None:
        self.config = config
        self.active_market_data_source = "bybit"
        self.active_rest_base_url = str(config.rest_base_url).rstrip("/")
        self._offline_market: dict[str, list[Candle]] = {}
        self._offline_rng: dict[str, Random] = {}
        self._offline_index: dict[str, int] = {}
        self._offline_last_advance_at: float = 0.0

    @classmethod
    def _network_short_circuit_active(cls) -> bool:
        return time.time() < cls._network_blocked_until

    @classmethod
    def _mark_network_blocked(cls, cooldown_sec: int = 120) -> None:
        cls._network_blocked_until = max(cls._network_blocked_until, time.time() + cooldown_sec)

    @classmethod
    def _clear_network_blocked(cls) -> None:
        cls._network_blocked_until = 0.0

    def _base_urls(self) -> list[str]:
        urls = [self.config.rest_base_url, *list(self.config.fallback_rest_base_urls)]
        deduped: list[str] = []
        for url in urls:
            normalized = str(url).rstrip("/")
            if normalized and normalized not in deduped:
                deduped.append(normalized)
        return deduped

    def _latest_closed_bar_start(self) -> datetime:
        interval_minutes = _interval_minutes(self.config.kline_interval)
        now = datetime.now(tz=UTC).replace(tzinfo=None)
        return _floor_time_to_interval(now, interval_minutes)

    def fetch_klines(self, symbol: str, limit: int | None = None) -> list[Candle]:
        if self._network_short_circuit_active():
            self._ensure_offline_market([symbol], max(limit or self.config.market_window_bars, 240))
            return self._offline_market_window([symbol], limit=limit)[symbol]
        try:
            payload = self._request_bybit_json(
                "/v5/market/kline",
                {
                    "category": self.config.category,
                    "symbol": symbol,
                    "interval": self.config.kline_interval,
                    "limit": limit or self.config.market_window_bars,
                },
            )
            if payload.get("retCode") != 0:
                raise RuntimeError(f"bybit_api_error:{payload.get('retCode')}:{payload.get('retMsg')}")
            self.active_market_data_source = "bybit"
            self._clear_network_blocked()
            return self._parse_bybit_klines(symbol, payload)
        except Exception as bybit_exc:  # noqa: BLE001
            try:
                payload = self._request_json_from_urls(
                    ["https://fapi.binance.com"],
                    "/fapi/v1/klines",
                    {
                        "symbol": symbol,
                        "interval": f"{self.config.kline_interval}m",
                        "limit": limit or self.config.market_window_bars,
                    },
                )
                self.active_market_data_source = "binance"
                self.active_rest_base_url = "https://fapi.binance.com"
                self._clear_network_blocked()
                return self._parse_binance_klines(symbol, payload)
            except Exception as binance_exc:  # noqa: BLE001
                try:
                    payload = self._request_json_from_urls(
                        ["https://api.binance.com"],
                        "/api/v3/klines",
                        {
                            "symbol": symbol,
                            "interval": f"{self.config.kline_interval}m",
                            "limit": limit or self.config.market_window_bars,
                        },
                    )
                    self.active_market_data_source = "binance_spot"
                    self.active_rest_base_url = "https://api.binance.com"
                    self._clear_network_blocked()
                    return self._parse_binance_klines(symbol, payload)
                except Exception as spot_exc:  # noqa: BLE001
                    if (
                        _is_connectivity_failure(bybit_exc)
                        and _is_connectivity_failure(binance_exc)
                        and _is_connectivity_failure(spot_exc)
                    ):
                        self._mark_network_blocked()
                    raise RuntimeError(f"{bybit_exc} || {binance_exc} || {spot_exc}") from spot_exc

    def fetch_market_window(self, symbols: list[str], limit: int | None = None) -> dict[str, list[Candle]]:
        if self._network_short_circuit_active():
            return self._offline_market_window(symbols, limit=limit)

        windows: dict[str, list[Candle]] = {}
        live_results: list[tuple[str, str]] = []
        max_workers = min(12, max(4, len(symbols)))

        def worker(symbol: str) -> tuple[str, list[Candle], str, str]:
            adapter = BybitFuturesAdapter(deepcopy(self.config))
            try:
                candles = adapter.fetch_klines(symbol, limit=limit)
                if candles:
                    return symbol, candles, adapter.active_market_data_source, adapter.active_rest_base_url
            except Exception:  # noqa: BLE001
                pass
            adapter._ensure_offline_market([symbol], max(limit or self.config.market_window_bars, 240))
            offline = adapter._offline_market_window([symbol], limit=limit)[symbol]
            return symbol, offline, "offline_simulated", "offline_simulated"

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            future_map = {executor.submit(worker, symbol): symbol for symbol in symbols}
            for future in as_completed(future_map):
                symbol, candles, source, base_url = future.result()
                windows[symbol] = candles
                if source != "offline_simulated":
                    live_results.append((source, base_url))

        if live_results:
            preferred = next((item for item in live_results if item[0] == "bybit"), live_results[0])
            self.active_market_data_source = preferred[0]
            self.active_rest_base_url = preferred[1]
            return windows

        self.active_market_data_source = "offline_simulated"
        self.active_rest_base_url = "offline_simulated"
        return windows

    def fetch_ticker(self, symbol: str) -> dict:
        if self._network_short_circuit_active():
            return self._offline_ticker(symbol)
        try:
            payload = self._request_bybit_json(
                "/v5/market/tickers",
                {
                    "category": self.config.category,
                    "symbol": symbol,
                },
            )
            if payload.get("retCode") != 0:
                raise RuntimeError(f"bybit_api_error:{payload.get('retCode')}:{payload.get('retMsg')}")
            item = (payload.get("result", {}) or {}).get("list", [{}])[0]
            self.active_market_data_source = "bybit"
            self._clear_network_blocked()
            return {
                "symbol": symbol,
                "last_price": float(item.get("lastPrice", 0.0) or 0.0),
                "mark_price": float(item.get("markPrice", 0.0) or 0.0),
            }
        except Exception as bybit_exc:  # noqa: BLE001
            try:
                ticker_payload = self._request_json_from_urls(
                    ["https://fapi.binance.com"],
                    "/fapi/v1/ticker/24hr",
                    {"symbol": symbol},
                )
                try:
                    premium_payload = self._request_json_from_urls(
                        ["https://fapi.binance.com"],
                        "/fapi/v1/premiumIndex",
                        {"symbol": symbol},
                    )
                except Exception:  # noqa: BLE001
                    premium_payload = {}
                self.active_market_data_source = "binance"
                self.active_rest_base_url = "https://fapi.binance.com"
                return {
                    "symbol": symbol,
                    "last_price": float(ticker_payload.get("lastPrice", 0.0) or 0.0),
                    "mark_price": float(premium_payload.get("markPrice", ticker_payload.get("lastPrice", 0.0)) or 0.0),
                }
            except Exception as binance_exc:  # noqa: BLE001
                try:
                    ticker_payload = self._request_json_from_urls(
                        ["https://api.binance.com"],
                        "/api/v3/ticker/24hr",
                        {"symbol": symbol},
                    )
                    self.active_market_data_source = "binance_spot"
                    self.active_rest_base_url = "https://api.binance.com"
                    self._clear_network_blocked()
                    return {
                        "symbol": symbol,
                        "last_price": float(ticker_payload.get("lastPrice", 0.0) or 0.0),
                        "mark_price": float(ticker_payload.get("weightedAvgPrice", ticker_payload.get("lastPrice", 0.0)) or 0.0),
                    }
                except Exception as spot_exc:  # noqa: BLE001
                    if (
                        _is_connectivity_failure(bybit_exc)
                        and _is_connectivity_failure(binance_exc)
                        and _is_connectivity_failure(spot_exc)
                    ):
                        self._mark_network_blocked()
                    self._ensure_offline_market([symbol], max(self.config.market_window_bars, 240))
                    return self._offline_ticker(symbol)

    def _request_bybit_json(self, path: str, params: dict) -> dict:
        return self._request_json_from_urls(self._base_urls(), path, params, update_primary=True)

    def _request_json_from_urls(
        self,
        base_urls: list[str],
        path: str,
        params: dict,
        update_primary: bool = False,
    ) -> dict:
        query = urlencode(params)
        errors: list[str] = []
        for base_url in base_urls:
            url = f"{base_url}{path}?{query}"
            request = Request(url, headers={"User-Agent": "paper-trading-engine/1.0"})
            try:
                with urlopen(request, timeout=self.config.request_timeout_sec) as response:
                    payload = json.loads(response.read().decode("utf-8"))
                if update_primary and self.config.rest_base_url != base_url:
                    self.config.rest_base_url = base_url
                self.active_rest_base_url = base_url
                return payload
            except HTTPError as exc:
                body = ""
                try:
                    body = exc.read().decode("utf-8", errors="ignore").strip()
                except Exception:  # noqa: BLE001
                    body = ""
                suffix = f":{body[:120]}" if body else ""
                errors.append(f"{base_url}:http_{exc.code}{suffix}")
            except socket.timeout:
                errors.append(f"{base_url}:timeout_{self.config.request_timeout_sec}s")
            except TimeoutError:
                errors.append(f"{base_url}:timeout_{self.config.request_timeout_sec}s")
            except URLError as exc:
                reason = getattr(exc, "reason", exc)
                reason_text = str(reason).strip().replace(" ", "_")
                if not reason_text:
                    reason_text = "unknown"
                errors.append(f"{base_url}:network_{reason_text}")
        raise RuntimeError("bybit_request_failed:" + " | ".join(errors))

    def _parse_bybit_klines(self, symbol: str, payload: dict) -> list[Candle]:
        candles: list[Candle] = []
        latest_closed_start = self._latest_closed_bar_start()
        for row in reversed(payload.get("result", {}).get("list", [])):
            candle_time = datetime.fromtimestamp(int(row[0]) / 1000, tz=UTC).replace(tzinfo=None)
            volume = float(row[5])
            if candle_time >= latest_closed_start:
                continue
            if volume <= 0:
                continue
            candles.append(
                Candle(
                    symbol=symbol,
                    timestamp=candle_time,
                    open=float(row[1]),
                    high=float(row[2]),
                    low=float(row[3]),
                    close=float(row[4]),
                    volume=volume,
                    event_flag=False,
                )
            )
        return candles

    def _parse_binance_klines(self, symbol: str, payload: list) -> list[Candle]:
        candles: list[Candle] = []
        latest_closed_start = self._latest_closed_bar_start()
        for row in payload:
            candle_time = datetime.fromtimestamp(int(row[0]) / 1000, tz=UTC).replace(tzinfo=None)
            volume = float(row[5])
            if candle_time >= latest_closed_start:
                continue
            if volume <= 0:
                continue
            candles.append(
                Candle(
                    symbol=symbol,
                    timestamp=candle_time,
                    open=float(row[1]),
                    high=float(row[2]),
                    low=float(row[3]),
                    close=float(row[4]),
                    volume=volume,
                    event_flag=False,
                )
            )
        return candles

    def _offline_market_window(self, symbols: list[str], limit: int | None = None) -> dict[str, list[Candle]]:
        bars = max(limit or self.config.market_window_bars, self.config.market_window_bars)
        self._ensure_offline_market(symbols, bars)
        if limit is not None and limit <= 3 and self._offline_should_advance():
            self._advance_offline_market(symbols)
        window_size = limit or self.config.market_window_bars
        return {symbol: self._offline_market[symbol][-window_size:] for symbol in symbols}

    def _ensure_offline_market(self, symbols: list[str], bars: int) -> None:
        if all(symbol in self._offline_market for symbol in symbols):
            self.active_market_data_source = "offline_simulated"
            self.active_rest_base_url = "offline_simulated"
            return
        interval_minutes = _interval_minutes(self.config.kline_interval)
        latest_closed_start = self._latest_closed_bar_start() - timedelta(minutes=interval_minutes)
        start_time = latest_closed_start - timedelta(minutes=interval_minutes * (bars - 1))
        for symbol in symbols:
            if symbol in self._offline_market:
                continue
            start_price = _offline_seed_price(symbol)
            self._offline_market[symbol] = generate_sample_market(
                symbol,
                start_price,
                start_time,
                bars,
                interval_minutes=interval_minutes,
            )
            self._offline_rng[symbol] = Random(sum(ord(char) for char in symbol) + int(start_price) * 13)
            self._offline_index[symbol] = len(self._offline_market[symbol])
        if self._offline_last_advance_at <= 0:
            self._offline_last_advance_at = time.time()
        self.active_market_data_source = "offline_simulated"
        self.active_rest_base_url = "offline_simulated"

    def _offline_should_advance(self) -> bool:
        interval_sec = max(int(self.config.offline_bar_interval_sec), 1)
        now = time.time()
        if now - self._offline_last_advance_at < interval_sec:
            return False
        self._offline_last_advance_at = now
        return True

    def _advance_offline_market(self, symbols: list[str]) -> None:
        self._ensure_offline_market(symbols, self.config.market_window_bars)
        interval_minutes = _interval_minutes(self.config.kline_interval)
        for symbol in symbols:
            series = self._offline_market[symbol]
            previous = series[-1]
            rng = self._offline_rng[symbol]
            index = self._offline_index[symbol]
            timestamp = previous.timestamp + timedelta(minutes=interval_minutes)
            regime_cycle = (index // 36) % 5
            if regime_cycle == 0:
                drift_factor = 0.0008
                vol = 0.0035
            elif regime_cycle == 1:
                drift_factor = -0.0009
                vol = 0.0045
            elif regime_cycle == 2:
                drift_factor = 0.0
                vol = 0.0028
            elif regime_cycle == 3:
                drift_factor = 0.0002
                vol = 0.0075
            else:
                drift_factor = 0.0
                vol = 0.0095

            shock = rng.uniform(-vol, vol)
            open_price = previous.close
            close_price = max(0.1, open_price * (1 + drift_factor + shock))
            high_price = max(open_price, close_price) * (1 + rng.uniform(0.0005, vol))
            low_price = min(open_price, close_price) * (1 - rng.uniform(0.0005, vol))
            baseline_volume = _offline_seed_volume(symbol)
            regime_volume_multiplier = {
                0: 1.0,
                1: 1.15,
                2: 0.85,
                3: 1.35,
                4: 1.6,
            }.get(regime_cycle, 1.0)
            shock_boost = 1 + min(abs(shock) * 60, 1.8)
            volume_noise = rng.uniform(0.85, 1.15)
            volume = baseline_volume * regime_volume_multiplier * shock_boost * volume_noise
            event_flag = regime_cycle == 4 and index % 12 == 0

            series.append(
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
            if len(series) > max(self.config.market_window_bars + 20, 260):
                del series[0]
            self._offline_index[symbol] = index + 1

    def _offline_ticker(self, symbol: str) -> dict:
        self._ensure_offline_market([symbol], self.config.market_window_bars)
        candle = self._offline_market[symbol][-1]
        return {
            "symbol": symbol,
            "last_price": float(candle.close),
            "mark_price": float(candle.close),
        }


def to_tradingview_symbol(symbol: str, market_source: str = "bybit") -> str:
    # TradingView symbol coverage is much more reliable on Binance spot/perp
    # than Bybit for the long-tail alt universe we scan in scalping mode.
    # Use Binance charts universally for USDT pairs to avoid broken widgets.
    if symbol.endswith("USDT"):
        return f"BINANCE:{symbol}"
    return f"BYBIT:{symbol}"


def _offline_seed_price(symbol: str) -> float:
    defaults = {
        "BTCUSDT": 68000.0,
        "ETHUSDT": 3400.0,
        "BNBUSDT": 580.0,
        "SOLUSDT": 160.0,
        "XRPUSDT": 1.15,
        "ADAUSDT": 0.72,
        "DOGEUSDT": 0.18,
        "AVAXUSDT": 38.0,
        "LINKUSDT": 18.0,
        "LTCUSDT": 92.0,
        "BCHUSDT": 510.0,
        "DOTUSDT": 8.5,
        "TRXUSDT": 0.13,
        "APTUSDT": 10.5,
        "ATOMUSDT": 11.5,
        "NEARUSDT": 7.2,
        "SUIUSDT": 1.65,
        "OPUSDT": 3.4,
        "ARBUSDT": 1.9,
        "INJUSDT": 32.0,
        "FILUSDT": 8.2,
        "ETCUSDT": 31.0,
        "UNIUSDT": 12.0,
        "AAVEUSDT": 118.0,
        "TONUSDT": 7.2,
        "SEIUSDT": 0.82,
        "JUPUSDT": 1.35,
        "WIFUSDT": 3.4,
        "PEPEUSDT": 0.000012,
        "SHIBUSDT": 0.000026,
        "FLOKIUSDT": 0.00024,
        "BONKUSDT": 0.000028,
        "RUNEUSDT": 7.1,
        "ICPUSDT": 14.5,
        "HBARUSDT": 0.12,
        "ALGOUSDT": 0.24,
        "VETUSDT": 0.047,
        "XLMUSDT": 0.14,
        "ENAUSDT": 1.08,
        "TAOUSDT": 420.0,
        "CRVUSDT": 0.56,
        "MKRUSDT": 2150.0,
        "PENDLEUSDT": 5.7,
        "GRTUSDT": 0.34,
        "KASUSDT": 0.16,
        "FTMUSDT": 0.86,
        "EOSUSDT": 0.82,
        "ZECUSDT": 28.0,
        "RNDRUSDT": 8.4,
        "IMXUSDT": 2.15,
        "ONDOUSDT": 1.1,
        "TIAUSDT": 12.5,
        "PYTHUSDT": 0.65,
        "DYDXUSDT": 2.9,
        "MATICUSDT": 0.92,
        "APEUSDT": 1.38,
        "SNXUSDT": 3.25,
        "COMPUSDT": 62.0,
        "GMXUSDT": 45.0,
        "LDOUSDT": 2.2,
    }
    return defaults.get(symbol, 100.0)


def _offline_seed_volume(symbol: str) -> float:
    defaults = {
        "BTCUSDT": 2_500_000_000.0,
        "ETHUSDT": 1_200_000_000.0,
        "BNBUSDT": 280_000_000.0,
        "SOLUSDT": 28_000_000.0,
        "XRPUSDT": 18_000_000.0,
        "ADAUSDT": 12_000_000.0,
        "DOGEUSDT": 34_000_000.0,
        "AVAXUSDT": 22_000_000.0,
        "LINKUSDT": 16_000_000.0,
        "LTCUSDT": 14_000_000.0,
        "BCHUSDT": 10_000_000.0,
        "DOTUSDT": 13_000_000.0,
        "TRXUSDT": 20_000_000.0,
        "APTUSDT": 15_000_000.0,
        "ATOMUSDT": 11_000_000.0,
        "NEARUSDT": 12_500_000.0,
        "SUIUSDT": 17_000_000.0,
        "OPUSDT": 15_500_000.0,
        "ARBUSDT": 16_500_000.0,
        "INJUSDT": 9_500_000.0,
        "FILUSDT": 11_000_000.0,
        "ETCUSDT": 8_000_000.0,
        "UNIUSDT": 9_000_000.0,
        "AAVEUSDT": 6_500_000.0,
        "TONUSDT": 21_000_000.0,
        "SEIUSDT": 19_000_000.0,
        "JUPUSDT": 24_000_000.0,
        "WIFUSDT": 32_000_000.0,
        "PEPEUSDT": 45_000_000.0,
        "SHIBUSDT": 52_000_000.0,
        "FLOKIUSDT": 38_000_000.0,
        "BONKUSDT": 41_000_000.0,
        "RUNEUSDT": 14_000_000.0,
        "ICPUSDT": 10_500_000.0,
        "HBARUSDT": 20_000_000.0,
        "ALGOUSDT": 14_500_000.0,
        "VETUSDT": 16_000_000.0,
        "XLMUSDT": 22_000_000.0,
        "ENAUSDT": 23_000_000.0,
        "TAOUSDT": 7_500_000.0,
        "CRVUSDT": 11_000_000.0,
        "MKRUSDT": 4_500_000.0,
        "PENDLEUSDT": 9_000_000.0,
        "GRTUSDT": 13_000_000.0,
        "KASUSDT": 17_000_000.0,
        "FTMUSDT": 12_500_000.0,
        "EOSUSDT": 10_000_000.0,
        "ZECUSDT": 6_500_000.0,
        "RNDRUSDT": 11_500_000.0,
        "IMXUSDT": 15_000_000.0,
        "ONDOUSDT": 18_000_000.0,
        "TIAUSDT": 13_500_000.0,
        "PYTHUSDT": 22_000_000.0,
        "DYDXUSDT": 12_000_000.0,
        "MATICUSDT": 19_000_000.0,
        "APEUSDT": 10_500_000.0,
        "SNXUSDT": 8_500_000.0,
        "COMPUSDT": 5_500_000.0,
        "GMXUSDT": 5_000_000.0,
        "LDOUSDT": 9_500_000.0,
    }
    return defaults.get(symbol, 5_000_000.0)


def _is_connectivity_failure(exc: Exception) -> bool:
    text = str(exc).lower()
    markers = (
        "network_",
        "timeout",
        "temporarily_unavailable",
        "connection_reset",
        "connection_refused",
        "name_or_service_not_known",
        "nodename_nor_servname",
        "ssl",
        "remote_end_closed_connection",
        "http_502",
        "http_503",
        "http_504",
    )
    return any(marker in text for marker in markers)


def _interval_minutes(interval: str) -> int:
    try:
        return int(interval)
    except ValueError:
        return 5


def _floor_time_to_interval(now: datetime, interval_minutes: int) -> datetime:
    floored_minute = now.minute - (now.minute % interval_minutes)
    return now.replace(minute=floored_minute, second=0, microsecond=0)
