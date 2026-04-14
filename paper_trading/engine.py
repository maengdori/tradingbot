from __future__ import annotations

import time
from dataclasses import asdict
from datetime import datetime

from .analytics import AnalyticsLayer
from .config import EngineConfig, apply_trading_mode
from .data_layer import DataLayer
from .execution import PaperExecutionLayer
from .exchange_adapter import BybitFuturesAdapter, to_tradingview_symbol
from .indicators import atr, ema, rolling_average
from .models import Candle, DataSnapshot, DecisionLog, EventLog, PortfolioState, Position
from .persistence import PersistenceLayer
from .regime import DirectionBiasLayer, MarketRegimeLayer
from .risk import RiskManager
from .sample_data import generate_sample_market
from .strategy import StrategyLayer
from .time_utils import now_kst


def _interval_minutes(value: str) -> int:
    try:
        return max(1, int(value))
    except (TypeError, ValueError):
        return 5


class PaperTradingEngine:
    def __init__(self, config: EngineConfig) -> None:
        self.config = apply_trading_mode(config)
        self.data_layer = DataLayer(
            self.config.strategy.min_candles_ready,
            expected_interval_minutes=_interval_minutes(self.config.exchange.kline_interval),
        )
        self.regime_layer = MarketRegimeLayer()
        self.bias_layer = DirectionBiasLayer()
        self.strategy_layer = StrategyLayer(self.config.strategy)
        self.risk_manager = RiskManager(self.config)
        self.execution_layer = PaperExecutionLayer(self.config.execution)
        self.analytics_layer = AnalyticsLayer()
        self.persistence = PersistenceLayer(self.config.output_dir)
        self.events: list[EventLog] = self.persistence.load_events()
        self.decisions: list[DecisionLog] = self.persistence.load_decisions()
        self.portfolio = self.persistence.load_state() or self._fresh_portfolio()
        if not self.portfolio.closed_trades:
            self.portfolio.closed_trades = self.persistence.load_trades()
        self._realtime_adapter: BybitFuturesAdapter | None = None
        self._last_processed_timestamp: datetime | None = None
        self._processed_bar_batches = 0
        self._entry_cooldown_until_monotonic: float | None = None

    def run_sample_session(self, reset_state: bool = True) -> dict:
        if reset_state:
            self.reset_runtime()
        interval_minutes = _interval_minutes(self.config.exchange.kline_interval)
        start_time = datetime(2026, 3, 30, 0, 0, 0)
        market = {
            "BTCUSDT": generate_sample_market("BTCUSDT", 68000, start_time, 180, interval_minutes=interval_minutes),
            "ETHUSDT": generate_sample_market("ETHUSDT", 3400, start_time, 180, interval_minutes=interval_minutes),
            "SOLUSDT": generate_sample_market("SOLUSDT", 160, start_time, 180, interval_minutes=interval_minutes),
            "XRPUSDT": generate_sample_market("XRPUSDT", 1, start_time, 180, interval_minutes=interval_minutes),
            "ADAUSDT": generate_sample_market("ADAUSDT", 1, start_time, 180, interval_minutes=interval_minutes),
        }
        return self.run_market(market)

    def run_live_snapshot(self, reset_state: bool = True) -> dict:
        if reset_state:
            self.reset_runtime()
        adapter = BybitFuturesAdapter(self.config.exchange)
        self._realtime_adapter = adapter
        market = adapter.fetch_market_window(
            self.config.symbols,
            limit=self.config.exchange.market_window_bars,
        )
        return self.run_market(market)

    def run_realtime_loop(
        self,
        poll_interval_sec: int = 15,
        max_cycles: int | None = None,
        reset_state: bool = True,
    ) -> dict:
        self.start_realtime_session(reset_state=reset_state)

        cycles = 0
        while max_cycles is None or cycles < max_cycles:
            processed = self.poll_realtime_once(poll_interval_sec=poll_interval_sec)
            if processed:
                cycles += 1

        return self._persist_and_build_payload()

    def start_realtime_session(self, reset_state: bool = True) -> dict:
        if reset_state:
            self.reset_runtime()

        self._realtime_adapter = BybitFuturesAdapter(self.config.exchange)
        cooldown_sec = max(0, int(self.config.execution.startup_entry_cooldown_sec or 0))
        self._entry_cooldown_until_monotonic = time.time() + cooldown_sec if cooldown_sec > 0 else None
        bootstrap_market = self._realtime_adapter.fetch_market_window(
            self.config.symbols,
            limit=self.config.exchange.market_window_bars,
        )
        bootstrap_market = {symbol: candles for symbol, candles in bootstrap_market.items() if candles}
        if not bootstrap_market:
            raise RuntimeError("no_bootstrap_market_data")
        self._warmup_market(bootstrap_market)
        self._last_processed_timestamp = min(series[-1].timestamp for series in bootstrap_market.values())
        initial_batch = {symbol: candles[-1] for symbol, candles in bootstrap_market.items()}
        self._process_bar_batch(initial_batch)
        return self._persist_and_build_payload()

    def poll_realtime_once(self, poll_interval_sec: int = 15) -> bool:
        time.sleep(poll_interval_sec)
        if self._realtime_adapter is None:
            self.start_realtime_session(reset_state=False)
        if self._realtime_adapter is None:
            return False
        quote_processed = self._manage_open_positions_from_quotes()
        latest_market = self._realtime_adapter.fetch_market_window(self.config.symbols, limit=3)
        next_timestamp = self._latest_common_timestamp(latest_market)
        if next_timestamp is None or (self._last_processed_timestamp and next_timestamp <= self._last_processed_timestamp):
            if quote_processed:
                self._revalue_equity()
                self._persist_and_build_payload()
            return False
        batch = {
            symbol: self._find_candle_by_timestamp(candles, next_timestamp)
            for symbol, candles in latest_market.items()
        }
        if any(candle is None for candle in batch.values()):
            return False
        self._process_bar_batch(batch)  # type: ignore[arg-type]
        self._last_processed_timestamp = next_timestamp
        self._persist_and_build_payload()
        return True

    def build_current_payload(self) -> dict:
        return self._persist_and_build_payload()

    def manual_close_position(self, symbol: str, exit_price: float, reason: str = "manual_exit") -> bool:
        target = next((position for position in self.portfolio.open_positions if position.symbol == symbol), None)
        if target is None:
            return False
        self._close_position(target, reason, exit_price, now_kst())
        self._revalue_equity()
        self._persist_and_build_payload()
        return True

    def switch_trading_mode(self, mode: str) -> str:
        previous = self.config.trading_mode
        self.config.trading_mode = mode
        self.config = apply_trading_mode(self.config)
        self.data_layer = DataLayer(
            self.config.strategy.min_candles_ready,
            expected_interval_minutes=_interval_minutes(self.config.exchange.kline_interval),
        )
        self.strategy_layer = StrategyLayer(self.config.strategy)
        self.risk_manager = RiskManager(self.config)
        self.execution_layer = PaperExecutionLayer(self.config.execution)
        self._realtime_adapter = None
        self._last_processed_timestamp = None
        self.portfolio.candidate_rankings = []
        self.persistence.save_effective_config(asdict(self.config))
        self._log(
            "INFO",
            "system",
            None,
            "trading_mode_switched",
            {"previous_mode": previous, "new_mode": self.config.trading_mode},
        )
        return self.config.trading_mode

    def run_market(self, market: dict[str, list[Candle]]) -> dict:
        bar_count = min(len(series) for series in market.values())
        for bar_index in range(bar_count):
            self._process_bar_batch({symbol: market[symbol][bar_index] for symbol in self.config.symbols})

        return self._persist_and_build_payload()

    def reset_runtime(self) -> None:
        self.events = []
        self.decisions = []
        self.portfolio = self._fresh_portfolio()
        self.data_layer = DataLayer(
            self.config.strategy.min_candles_ready,
            expected_interval_minutes=_interval_minutes(self.config.exchange.kline_interval),
        )
        self._realtime_adapter = None
        self._last_processed_timestamp = None
        self._processed_bar_batches = 0
        self._entry_cooldown_until_monotonic = None

    def _open_new_positions(self, candidates: list) -> None:
        cooldown_remaining = self._startup_entry_cooldown_remaining_sec()
        if cooldown_remaining > 0:
            for candidate in candidates:
                self._decision(
                    candidate,
                    candidate.regime,
                    candidate.direction_bias,
                    "blocked",
                    candidate.score,
                    "startup_warmup",
                    {"remaining_sec": cooldown_remaining},
                )
            return
        for candidate in sorted(candidates, key=lambda item: item.score, reverse=True)[: self.config.strategy.top_candidates_per_cycle]:
            if any(position.symbol == candidate.symbol for position in self.portfolio.open_positions):
                self._decision(candidate, candidate.regime, candidate.direction_bias, "skip", candidate.score, "already_open", {})
                continue
            position = self.execution_layer.execute_entry(candidate, atr_ratio=1.0)
            if position.entry_price <= 0 or position.position_size <= 0 or position.stop_loss <= 0:
                self._log(
                    "WARN",
                    "execution",
                    candidate.symbol,
                    "position_rejected",
                    {
                        "reason": "invalid_position_values",
                        "entry_price": position.entry_price,
                        "position_size": position.position_size,
                        "stop_loss": position.stop_loss,
                    },
                )
                self._decision(
                    candidate,
                    candidate.regime,
                    candidate.direction_bias,
                    "skip",
                    candidate.score,
                    "invalid_position_values",
                    {
                        "entry_price": position.entry_price,
                        "position_size": position.position_size,
                        "stop_loss": position.stop_loss,
                    },
                )
                continue
            self.portfolio.open_positions.append(position)
            self.portfolio.cash_balance = round(self.portfolio.cash_balance - position.allocated_capital, 2)
            self.portfolio.total_trades_executed += 1
            self._log("INFO", "execution", candidate.symbol, "position_opened", {
                "score": candidate.score,
                "leverage": candidate.leverage,
                "entry_type": candidate.entry_type,
                "side": candidate.side,
            })
            self._decision(candidate, candidate.regime, candidate.direction_bias, "entered", candidate.score, "paper_entry", {"side": candidate.side})

    def _mark_to_market(self, market: dict[str, list[Candle]], bar_index: int, regime_map: dict[str, str]) -> None:
        close_queue: list[tuple[Position, str, float, datetime]] = []

        for position in list(self.portfolio.open_positions):
            candle = market[position.symbol][bar_index]
            regime = regime_map.get(position.symbol, "no_trade")

            if regime == "event_risk":
                close_queue.append((position, "risk_exit", candle.close, candle.timestamp))
                continue
            if (position.side == "LONG" and regime == "bear_trend") or (position.side == "SHORT" and regime == "bull_trend"):
                close_queue.append((position, "trend_reversal", candle.close, candle.timestamp))
                continue
            if regime in {"range", "no_trade"} and not position.tp1_hit and position.bars_held >= 6 and position.unrealized_pnl <= -(position.risk_per_trade * 0.1):
                close_queue.append((position, "risk_exit", candle.close, candle.timestamp))
                continue

            action = self.execution_layer.update_position(
                position,
                candle.high,
                candle.low,
                candle.close,
                context={"close": candle.close, "high": candle.high, "low": candle.low, "regime": regime},
            )
            if not action:
                continue
            if action["action"] == "partial_tp1":
                self._apply_partial_tp(position, action["price"], candle.timestamp)
                continue
            if action["action"] == "close":
                close_queue.append((position, action["reason"], action["price"], candle.timestamp))

        for position, exit_reason, exit_price, exit_time in close_queue:
            self._close_position(position, exit_reason, exit_price, exit_time)

        self.portfolio.unrealized_pnl = round(sum(position.unrealized_pnl for position in self.portfolio.open_positions), 2)

    def _mark_to_market_batch(self, candle_batch: dict[str, Candle], regime_map: dict[str, str]) -> None:
        close_queue: list[tuple[Position, str, float, datetime]] = []

        for position in list(self.portfolio.open_positions):
            candle = candle_batch[position.symbol]
            regime = regime_map.get(position.symbol, "no_trade")

            if regime == "event_risk":
                close_queue.append((position, "risk_exit", candle.close, candle.timestamp))
                continue
            if (position.side == "LONG" and regime == "bear_trend") or (position.side == "SHORT" and regime == "bull_trend"):
                close_queue.append((position, "trend_reversal", candle.close, candle.timestamp))
                continue
            if regime in {"range", "no_trade"} and not position.tp1_hit and position.bars_held >= 6 and position.unrealized_pnl <= -(position.risk_per_trade * 0.1):
                close_queue.append((position, "risk_exit", candle.close, candle.timestamp))
                continue

            action = self.execution_layer.update_position(
                position,
                candle.high,
                candle.low,
                candle.close,
                context=self._build_exit_context(position.symbol, candle, regime),
            )
            if not action:
                continue
            if action["action"] == "partial_tp1":
                self._apply_partial_tp(position, action["price"], candle.timestamp)
                continue
            if action["action"] == "close":
                close_queue.append((position, action["reason"], action["price"], candle.timestamp))

        for position, exit_reason, exit_price, exit_time in close_queue:
            self._close_position(position, exit_reason, exit_price, exit_time)

        self.portfolio.unrealized_pnl = round(sum(position.unrealized_pnl for position in self.portfolio.open_positions), 2)

    def _apply_partial_tp(self, position: Position, price: float, at_time: datetime) -> None:
        original_allocated = position.allocated_capital
        realized = self.execution_layer.partial_take_profit(position, price, self.config.execution.tp1_close_ratio)
        released_capital = round(original_allocated - position.allocated_capital, 2)
        self.portfolio.realized_pnl = round(self.portfolio.realized_pnl + realized, 2)
        self.portfolio.daily_pnl = round(self.portfolio.daily_pnl + realized, 2)
        self.portfolio.cash_balance = round(self.portfolio.cash_balance + released_capital + realized, 2)
        if self.config.risk.breakeven_after_tp1:
            position.stop_loss = position.average_entry_price
        self._log("INFO", "execution", position.symbol, "position_partially_closed", {"realized": realized, "price": price})
        self._decision_from_position(position, "partial_exit", position.score, "tp1_hit", {"time": at_time.isoformat()})

    def _close_position(self, position: Position, exit_reason: str, exit_price: float, exit_time: datetime) -> None:
        realized_before_close = position.realized_pnl
        trade = self.execution_layer.close_position(
            position,
            exit_price=exit_price,
            exit_reason=exit_reason,
            exit_time=exit_time,
            equity_before_close=max(self.portfolio.total_balance, 1.0),
            exit_context=position.latest_context,
        )
        self.portfolio.closed_trades.append(trade)
        incremental_realized = round(trade.pnl - realized_before_close, 2)
        self.portfolio.realized_pnl = round(self.portfolio.realized_pnl + incremental_realized, 2)
        self.portfolio.daily_pnl = round(self.portfolio.daily_pnl + incremental_realized, 2)
        self.portfolio.cash_balance = round(self.portfolio.cash_balance + position.allocated_capital + incremental_realized, 2)
        self.portfolio.open_positions = [
            open_position
            for open_position in self.portfolio.open_positions
            if not (open_position.symbol == position.symbol and open_position.entry_time == position.entry_time)
        ]
        if trade.pnl < 0:
            self.portfolio.consecutive_losses += 1
        else:
            self.portfolio.consecutive_losses = 0
        self._log("INFO", "execution", position.symbol, "position_closed", {"exit_reason": exit_reason, "pnl": trade.pnl})
        self._decision_from_position(position, "closed", position.score, exit_reason, {"pnl": trade.pnl})

    def _manage_open_positions_from_quotes(self) -> bool:
        if self._realtime_adapter is None or not self.portfolio.open_positions:
            return False

        quote_changed = False
        close_queue: list[tuple[Position, str, float, datetime]] = []
        now = now_kst()

        for position in list(self.portfolio.open_positions):
            try:
                ticker = self._realtime_adapter.fetch_ticker(position.symbol)
            except Exception as exc:  # noqa: BLE001
                self._log("WARN", "execution", position.symbol, "quote_fetch_failed", {"error": str(exc)})
                continue

            live_price = float(ticker.get("mark_price") or ticker.get("last_price") or 0.0)
            if live_price <= 0:
                continue

            live_context = dict(position.latest_context or {})
            live_context.update(
                {
                    "close": live_price,
                    "high": max(float(live_context.get("high", live_price) or live_price), live_price),
                    "low": min(float(live_context.get("low", live_price) or live_price), live_price),
                    "quote_last_price": float(ticker.get("last_price") or live_price),
                    "quote_mark_price": float(ticker.get("mark_price") or live_price),
                    "quote_timestamp": now.isoformat(),
                    "quote_source": self._realtime_adapter.active_market_data_source,
                    "quote_exit_mode": self.config.execution.mode_profile,
                }
            )

            action = self.execution_layer.update_position_from_quote(position, live_price, context=live_context)
            quote_changed = True
            if not action:
                continue
            close_queue.append((position, action["reason"], action["price"], now))

        for position, exit_reason, exit_price, exit_time in close_queue:
            self._close_position(position, exit_reason, exit_price, exit_time)

        self.portfolio.unrealized_pnl = round(sum(position.unrealized_pnl for position in self.portfolio.open_positions), 2)
        return quote_changed or bool(close_queue)

    def _revalue_equity(self) -> None:
        self.portfolio.total_balance = round(
            self.portfolio.cash_balance + sum(item.allocated_capital for item in self.portfolio.open_positions) + self.portfolio.unrealized_pnl,
            2,
        )
        if not self.portfolio.open_positions and self.portfolio.system_state == "RISK_STOP":
            self.portfolio.system_state = "NO_TRADE"
        elif self.portfolio.system_state != "RISK_STOP":
            self.portfolio.system_state = "RUNNING"

    def _roll_daily_state(self, cycle_time: datetime) -> None:
        day_key = cycle_time.date().isoformat()
        if self.portfolio.last_processed_day and self.portfolio.last_processed_day != day_key:
            self.portfolio.daily_pnl = 0.0
            self.portfolio.consecutive_losses = 0
            if self.portfolio.system_state == "RISK_STOP":
                self.portfolio.system_state = "RUNNING"
            self._log("INFO", "system", None, "daily_reset", {"day": day_key})
        self.portfolio.last_processed_day = day_key

    def _persist_and_build_payload(self) -> dict:
        long_exposure, short_exposure, group_exposure = self.risk_manager.exposure_snapshot(self.portfolio)
        payload = self.analytics_layer.dashboard_payload(
            self.portfolio,
            self.portfolio.closed_trades,
            self.events,
            self.decisions,
            {
                "long_exposure_pct": round(long_exposure * 100, 2),
                "short_exposure_pct": round(short_exposure * 100, 2),
                "group_exposure_pct": {key: round(value * 100, 2) for key, value in group_exposure.items()},
            },
            self._chart_context(),
        )
        self.persistence.save_state(self.portfolio)
        self.persistence.save_trades(self.portfolio.closed_trades)
        self.persistence.save_events(self.events)
        self.persistence.save_decisions(self.decisions[-self.config.decision_log_limit :])
        self.persistence.save_dashboard_data(payload)
        return payload

    def _process_bar_batch(self, candle_batch: dict[str, Candle]) -> None:
        self._processed_bar_batches += 1
        regime_map: dict[str, str] = {}
        processed_items: list[tuple[Candle, DataSnapshot, str, str]] = []
        candidates = []
        cycle_time = candle_batch[self.config.symbols[0]].timestamp
        self._roll_daily_state(cycle_time)
        last_regime = "no_trade"

        for symbol in self.config.symbols:
            candle = candle_batch[symbol]
            snapshot = self.data_layer.ingest(candle)
            regime = self.regime_layer.classify(snapshot)
            bias = self.bias_layer.decide(snapshot, regime)
            regime_map[symbol] = regime
            last_regime = regime
            processed_items.append((candle, snapshot, regime, bias))

        self.portfolio.market_state = last_regime  # type: ignore[assignment]
        self._mark_to_market_batch(candle_batch, regime_map)

        for candle, snapshot, regime, bias in processed_items:
            if not snapshot.valid and snapshot.validation_notes != ["insufficient_candles"]:
                self._log("WARN", "data", candle.symbol, "snapshot_invalid", {"notes": snapshot.validation_notes})
                self._decision(candle, regime, bias, "skip", None, "invalid_data", {"notes": snapshot.validation_notes})
                continue

            allowed, reason = self.risk_manager.trading_allowed(self.portfolio, snapshot.indicators.atr_ratio)
            if not allowed:
                self.portfolio.system_state = "RISK_STOP"
                self._log("WARN", "risk", candle.symbol, "trading_blocked", {"reason": reason})
                self._decision(candle, regime, bias, "blocked", None, reason, {})
                continue

            provisional = self.risk_manager.provisional_context(self.portfolio, snapshot.indicators.atr_ratio, regime)
            candidate = self.strategy_layer.evaluate(snapshot, regime, bias, provisional)
            if candidate is None:
                self._decision(candle, regime, bias, "skip", None, "no_signal", {})
                continue

            candidate.leverage = self.risk_manager.apply_dynamic_leverage(candidate, snapshot.indicators.atr_ratio, regime)
            valid_candidate, candidate_reason = self.risk_manager.validate_candidate(candidate, self.portfolio)
            if not valid_candidate:
                self._log("INFO", "risk", candle.symbol, "candidate_rejected", {"reason": candidate_reason, "score": candidate.score})
                self._decision(candle, regime, bias, "rejected", candidate.score, candidate_reason, {"entry_type": candidate.entry_type})
                continue
            if candidate.score < self.config.strategy.score_reject_threshold:
                self._log("INFO", "strategy", candle.symbol, "candidate_below_threshold", {"score": candidate.score})
                self._decision(candle, regime, bias, "rejected", candidate.score, "score_below_threshold", {"entry_type": candidate.entry_type})
                continue
            self._decision(candle, regime, bias, "candidate", candidate.score, "eligible", {"entry_type": candidate.entry_type})
            candidates.append(candidate)

        self.portfolio.candidate_rankings = [
            {
                "symbol": candidate.symbol,
                "score": candidate.score,
                "side": candidate.side,
                "entry_type": candidate.entry_type,
                "direction_bias": candidate.direction_bias,
                "leverage": candidate.leverage,
                "risk_per_trade": candidate.risk_per_trade,
            }
            for candidate in sorted(candidates, key=lambda item: item.score, reverse=True)
        ]
        self._open_new_positions(candidates)
        self.portfolio.timestamp = cycle_time.isoformat()
        self._revalue_equity()

    def _build_exit_context(self, symbol: str, candle: Candle, regime: str) -> dict:
        buffer = self.data_layer.buffers.get(symbol)
        candles = buffer.candles if buffer and buffer.candles else [candle]
        closes = [item.close for item in candles[-3:]]
        momentum = 0.0
        if len(closes) >= 2 and closes[0]:
            momentum = (closes[-1] - closes[0]) / closes[0] * 100
        all_closes = [item.close for item in candles]
        all_highs = [item.high for item in candles]
        all_lows = [item.low for item in candles]
        all_volumes = [item.volume for item in candles]
        ema20 = ema(all_closes[-50:], 20)
        atr_value = atr(all_highs[-30:], all_lows[-30:], all_closes[-30:], 14)
        baseline_atr = atr(all_highs[-60:], all_lows[-60:], all_closes[-60:], 30)
        avg_volume = rolling_average(all_volumes, 20)
        return {
            "close": round(candle.close, 6),
            "open": round(candle.open, 6),
            "high": round(candle.high, 6),
            "low": round(candle.low, 6),
            "volume": round(candle.volume, 2),
            "regime": regime,
            "atr_ratio": round(atr_value / baseline_atr, 4) if baseline_atr else 0.0,
            "volume_ratio": round(candle.volume / avg_volume, 4) if avg_volume else 0.0,
            "distance_to_ema20_pct": round(abs(candle.close - ema20) / candle.close * 100, 4) if candle.close else 0.0,
            "short_term_momentum_pct": round(momentum, 4),
        }

    def _warmup_market(self, market: dict[str, list[Candle]]) -> None:
        warmup_length = min(len(series) for series in market.values()) - 1
        if warmup_length <= 0:
            return
        for bar_index in range(warmup_length):
            for symbol in self.config.symbols:
                self.data_layer.ingest(market[symbol][bar_index])

    def _latest_common_timestamp(self, market: dict[str, list[Candle]]) -> datetime | None:
        common = set(candle.timestamp for candle in market[self.config.symbols[0]])
        for symbol in self.config.symbols[1:]:
            common &= {candle.timestamp for candle in market[symbol]}
        return max(common) if common else None

    def _find_candle_by_timestamp(self, candles: list[Candle], target: datetime) -> Candle | None:
        for candle in reversed(candles):
            if candle.timestamp == target:
                return candle
        return None

    @property
    def processed_bar_batches(self) -> int:
        return self._processed_bar_batches

    def _chart_context(self) -> dict:
        focus_symbols = [
            position.symbol for position in self.portfolio.open_positions
        ] or [item["symbol"] for item in self.portfolio.candidate_rankings[:5]] or self.config.symbols
        default_symbol = focus_symbols[0]
        market_source = (
            self._realtime_adapter.active_market_data_source
            if self._realtime_adapter is not None
            else "bybit"
        )
        recent_candles = {
            symbol: [
                {
                    "timestamp": candle.timestamp.isoformat(),
                    "open": candle.open,
                    "high": candle.high,
                    "low": candle.low,
                    "close": candle.close,
                    "volume": candle.volume,
                }
                for candle in (self.data_layer.buffers.get(symbol).candles[-80:] if self.data_layer.buffers.get(symbol) else [])
            ]
            for symbol in focus_symbols
        }
        return {
            "timeframe": self.config.exchange.kline_interval,
            "trading_mode": self.config.trading_mode,
            "trading_mode_label": "스켈핑모드" if self.config.trading_mode == "scalping" else "단타모드",
            "default_symbol": default_symbol,
            "symbols": focus_symbols,
            "watching_count": len(self.config.symbols),
            "watching_symbols": self.config.symbols,
            "tv_symbols": {
                symbol: to_tradingview_symbol(symbol, market_source=market_source)
                for symbol in self.config.symbols
            },
            "latest_prices": {
                symbol: round(buffer.candles[-1].close, 6)
                for symbol, buffer in self.data_layer.buffers.items()
                if buffer.candles
            },
            "recent_candles": recent_candles,
            "has_recent_candles": any(recent_candles.get(symbol) for symbol in focus_symbols),
            "venue": self.config.exchange.venue,
            "market_data_source": market_source,
        }

    def _chart_context(self) -> dict:
        focus_symbols = [
            position.symbol for position in self.portfolio.open_positions
        ] or [item["symbol"] for item in self.portfolio.candidate_rankings[:5]] or self.config.symbols
        default_symbol = focus_symbols[0]
        market_source = (
            self._realtime_adapter.active_market_data_source
            if self._realtime_adapter is not None
            else "bybit"
        )
        recent_candles = {
            symbol: [
                {
                    "timestamp": candle.timestamp.isoformat(),
                    "open": candle.open,
                    "high": candle.high,
                    "low": candle.low,
                    "close": candle.close,
                    "volume": candle.volume,
                }
                for candle in (self.data_layer.buffers.get(symbol).candles[-80:] if self.data_layer.buffers.get(symbol) else [])
            ]
            for symbol in focus_symbols
        }
        return {
            "timeframe": self.config.exchange.kline_interval,
            "trading_mode": self.config.trading_mode,
            "trading_mode_label": "스켈핑모드" if self.config.trading_mode == "scalping" else "단타모드",
            "default_symbol": default_symbol,
            "symbols": focus_symbols,
            "watching_count": len(self.config.symbols),
            "watching_symbols": self.config.symbols,
            "tv_symbols": {
                symbol: to_tradingview_symbol(symbol, market_source=market_source)
                for symbol in self.config.symbols
            },
            "latest_prices": {
                symbol: round(buffer.candles[-1].close, 6)
                for symbol, buffer in self.data_layer.buffers.items()
                if buffer.candles
            },
            "recent_candles": recent_candles,
            "has_recent_candles": any(recent_candles.get(symbol) for symbol in focus_symbols),
            "market_timestamp": self.portfolio.timestamp,
            "processed_bar_batches": self._processed_bar_batches,
            "venue": self.config.exchange.venue,
            "market_data_source": market_source,
        }

    def _chart_context(self) -> dict:
        focus_symbols = [
            position.symbol for position in self.portfolio.open_positions
        ] or [item["symbol"] for item in self.portfolio.candidate_rankings[:5]] or self.config.symbols
        default_symbol = focus_symbols[0]
        market_source = (
            self._realtime_adapter.active_market_data_source
            if self._realtime_adapter is not None
            else "bybit"
        )
        recent_candles = {
            symbol: [
                {
                    "timestamp": candle.timestamp.isoformat(),
                    "open": candle.open,
                    "high": candle.high,
                    "low": candle.low,
                    "close": candle.close,
                    "volume": candle.volume,
                }
                for candle in (self.data_layer.buffers.get(symbol).candles[-80:] if self.data_layer.buffers.get(symbol) else [])
            ]
            for symbol in focus_symbols
        }
        return {
            "timeframe": self.config.exchange.kline_interval,
            "trading_mode": self.config.trading_mode,
            "trading_mode_label": "스켈핑모드" if self.config.trading_mode == "scalping" else "단타모드",
            "default_symbol": default_symbol,
            "symbols": focus_symbols,
            "watching_count": len(self.config.symbols),
            "watching_symbols": self.config.symbols,
            "tv_symbols": {
                symbol: to_tradingview_symbol(symbol, market_source=market_source)
                for symbol in self.config.symbols
            },
            "latest_prices": {
                symbol: buffer.candles[-1].close
                for symbol, buffer in self.data_layer.buffers.items()
                if buffer.candles
            },
            "recent_candles": recent_candles,
            "has_recent_candles": any(recent_candles.get(symbol) for symbol in focus_symbols),
            "market_timestamp": self.portfolio.timestamp,
            "processed_bar_batches": self._processed_bar_batches,
            "venue": self.config.exchange.venue,
            "market_data_source": market_source,
        }

    def _chart_context(self) -> dict:
        focus_symbols = [
            position.symbol for position in self.portfolio.open_positions
        ] or [item["symbol"] for item in self.portfolio.candidate_rankings[:5]] or self.config.symbols
        default_symbol = focus_symbols[0]
        market_source = (
            self._realtime_adapter.active_market_data_source
            if self._realtime_adapter is not None
            else "bybit"
        )
        recent_candles = {
            symbol: [
                {
                    "timestamp": candle.timestamp.isoformat(),
                    "open": candle.open,
                    "high": candle.high,
                    "low": candle.low,
                    "close": candle.close,
                    "volume": candle.volume,
                }
                for candle in (self.data_layer.buffers.get(symbol).candles[-80:] if self.data_layer.buffers.get(symbol) else [])
            ]
            for symbol in focus_symbols
        }
        return {
            "timeframe": self.config.exchange.kline_interval,
            "trading_mode": self.config.trading_mode,
            "trading_mode_label": "스켈핑모드" if self.config.trading_mode == "scalping" else "단타모드",
            "default_symbol": default_symbol,
            "symbols": focus_symbols,
            "watching_count": len(self.config.symbols),
            "watching_symbols": self.config.symbols,
            "tv_symbols": {
                symbol: to_tradingview_symbol(symbol, market_source=market_source)
                for symbol in self.config.symbols
            },
            "latest_prices": {
                symbol: buffer.candles[-1].close
                for symbol, buffer in self.data_layer.buffers.items()
                if buffer.candles
            },
            "recent_candles": recent_candles,
            "has_recent_candles": any(recent_candles.get(symbol) for symbol in focus_symbols),
            "market_timestamp": self.portfolio.timestamp,
            "processed_bar_batches": self._processed_bar_batches,
            "startup_entry_cooldown_remaining_sec": self._startup_entry_cooldown_remaining_sec(),
            "venue": self.config.exchange.venue,
            "market_data_source": market_source,
        }

    def _fresh_portfolio(self) -> PortfolioState:
        return PortfolioState(
            timestamp=now_kst().isoformat(),
            total_balance=self.config.risk.account_balance,
            cash_balance=self.config.risk.account_balance,
            unrealized_pnl=0.0,
            realized_pnl=0.0,
            daily_pnl=0.0,
            open_positions=[],
            closed_trades=[],
            system_state="RUNNING",
            market_state="no_trade",
            candidate_rankings=[],
            last_processed_day="",
            total_trades_executed=0,
        )

    def _startup_entry_cooldown_remaining_sec(self) -> int:
        if self._realtime_adapter is None or self._entry_cooldown_until_monotonic is None:
            return 0
        return max(0, int(round(self._entry_cooldown_until_monotonic - time.time())))

    def _decision(self, source, regime: str, bias: str, action: str, score: int | None, reason: str, context: dict) -> None:
        timestamp = source.timestamp.isoformat()
        symbol = source.symbol
        self.decisions.append(
            DecisionLog(
                timestamp=timestamp,
                symbol=symbol,
                regime=regime,  # type: ignore[arg-type]
                direction_bias=bias,  # type: ignore[arg-type]
                action=action,
                score=score,
                reason=reason,
                context=context,
            )
        )
        if len(self.decisions) > self.config.decision_log_limit:
            self.decisions = self.decisions[-self.config.decision_log_limit :]

    def _decision_from_position(self, position: Position, action: str, score: int | None, reason: str, context: dict) -> None:
        self.decisions.append(
            DecisionLog(
                timestamp=now_kst().isoformat(),
                symbol=position.symbol,
                regime=position.market_state,
                direction_bias="both",
                action=action,
                score=score,
                reason=reason,
                context=context,
            )
        )

    def _log(self, level: str, category: str, symbol: str | None, message: str, context: dict) -> None:
        self.events.append(
            EventLog(
                timestamp=now_kst().isoformat(),
                level=level,
                category=category,
                symbol=symbol,
                message=message,
                context=context,
            )
        )
