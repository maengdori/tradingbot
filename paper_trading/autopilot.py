from __future__ import annotations

import time
import uuid
from copy import deepcopy
from dataclasses import asdict
from datetime import datetime

from .config import EngineConfig
from .engine import PaperTradingEngine
from .exchange_adapter import BybitFuturesAdapter
from .optimizer import SelfOptimizer
from .persistence import PersistenceLayer
from .time_utils import now_kst, today_kst_iso


class AutopilotManager:
    def __init__(self, config: EngineConfig) -> None:
        self.config = config
        self.engine = PaperTradingEngine(config)
        self.optimizer = SelfOptimizer()
        self.persistence = PersistenceLayer(config.output_dir)
        self.state = self._bootstrap_state()
        self._last_snapshot_at = 0.0
        self._engine_started = False

    def _retry_delay_sec(self, base_delay_sec: int) -> int:
        retry_count = max(1, int(self.state["startup_retry_count"]))
        scaled = base_delay_sec * (2 ** min(retry_count - 1, 4))
        return min(max(base_delay_sec, scaled), 60)

    def _mark_retry(self, error_text: str, startup: bool) -> int:
        self.state["status"] = "RETRYING"
        self.state["last_error"] = f"startup_failed:{error_text}" if startup else error_text
        self.state["last_retry_at"] = now_kst().isoformat()
        self.state["startup_retry_count"] = int(self.state["startup_retry_count"]) + 1
        self.state["last_heartbeat"] = now_kst().isoformat()
        delay_sec = self._retry_delay_sec(3)
        self.state["next_retry_delay_sec"] = delay_sec
        return delay_sec

    def run_realtime(
        self,
        poll_interval_sec: int = 1,
        max_cycles: int | None = None,
        reset_state: bool = True,
    ) -> dict:
        if reset_state:
            self.persistence.clear_runtime_outputs()
            self.persistence.save_manual_actions([])
            self.state["session_id"] = uuid.uuid4().hex[:12]
            self.state["bars_processed"] = 0
            self.state["last_review_at"] = None
            self.state["last_review_bar"] = 0
            self.state["last_review_trade_count"] = 0
            self.state["latest_review"] = None
            self.state["latest_applied_change"] = None
            self.state["applied_changes_today"] = 0
            self.state["current_day"] = today_kst_iso()
            self.engine.reset_runtime()
        self.persistence.save_effective_config(asdict(self.config))
        self.persistence.save_autopilot_policy(self._policy_payload())
        self._ensure_engine_started(reset_state=reset_state, retry_delay_sec=max(3, poll_interval_sec))

        processed_cycles = 0
        while max_cycles is None or processed_cycles < max_cycles:
            loop_started = time.time()
            try:
                if not self._engine_started:
                    self._ensure_engine_started(reset_state=False, retry_delay_sec=max(3, poll_interval_sec))
                self._process_manual_actions()
                processed = self.engine.poll_realtime_once(poll_interval_sec=poll_interval_sec)
                self.state["last_heartbeat"] = now_kst().isoformat()
                self.state["status"] = "RUNNING"
                self.state["bars_processed"] = self.engine.processed_bar_batches

                if processed:
                    processed_cycles += 1
                    review = self._maybe_review_and_patch()
                    payload = self.engine.build_current_payload()
                    if review:
                        self.state["latest_review"] = review
                    self._publish(payload, force_snapshot=True)
                else:
                    payload = self.engine.build_current_payload()
                    self._publish(payload, force_snapshot=False)
            except Exception as exc:  # noqa: BLE001
                delay_sec = self._mark_retry(str(exc), startup=False)
                self._engine_started = False
                payload = self.engine.build_current_payload()
                self._publish(payload, force_snapshot=True)
                time.sleep(max(delay_sec, poll_interval_sec))

            self.state["last_loop_duration_sec"] = round(time.time() - loop_started, 3)

        final_payload = self.engine.build_current_payload()
        self._publish(final_payload, force_snapshot=True)
        return final_payload

    def _ensure_engine_started(self, reset_state: bool, retry_delay_sec: int) -> None:
        while not self._engine_started:
            try:
                initial_payload = self.engine.start_realtime_session(reset_state=reset_state)
                self.state["status"] = "RUNNING"
                self.state["last_error"] = ""
                self.state["last_heartbeat"] = now_kst().isoformat()
                self.state["last_retry_at"] = None
                self.state["startup_retry_count"] = 0
                self.state["next_retry_delay_sec"] = 0
                self.state["bars_processed"] = self.engine.processed_bar_batches
                self._engine_started = True
                self._publish(initial_payload, force_snapshot=True)
                return
            except Exception as exc:  # noqa: BLE001
                delay_sec = self._mark_retry(str(exc), startup=True)
                self._publish(self.engine.build_current_payload(), force_snapshot=True)
                time.sleep(max(delay_sec, retry_delay_sec))
                reset_state = False

    def _bootstrap_state(self) -> dict:
        persisted = self.persistence.load_autopilot_status()
        return {
            "status": persisted.get("status", "BOOTING"),
            "started_at": now_kst().isoformat(),
            "session_id": uuid.uuid4().hex[:12],
            "last_heartbeat": now_kst().isoformat(),
            "last_loop_duration_sec": 0.0,
            "bars_processed": persisted.get("bars_processed", 0),
            "last_review_at": persisted.get("last_review_at"),
            "last_review_bar": persisted.get("last_review_bar", 0),
            "last_review_trade_count": persisted.get("last_review_trade_count", 0),
            "applied_changes_today": 0,
            "applied_changes_total": persisted.get("applied_changes_total", 0),
            "current_day": today_kst_iso(),
            "last_error": "",
            "startup_retry_count": persisted.get("startup_retry_count", 0),
            "last_retry_at": persisted.get("last_retry_at"),
            "next_retry_delay_sec": persisted.get("next_retry_delay_sec", 0),
            "latest_review": persisted.get("latest_review"),
            "latest_applied_change": persisted.get("latest_applied_change"),
            "allowed_fields": list(self.config.autopilot.allowed_fields),
            "autonomous_scope": [
                "paper_entry",
                "paper_exit",
                "manual_paper_exit",
                "approved_parameter_patch",
            ],
        }

    def _maybe_review_and_patch(self) -> dict | None:
        autopilot = self.config.autopilot
        closed_trade_count = len(self.engine.portfolio.closed_trades)
        new_closed_trades = closed_trade_count - int(self.state["last_review_trade_count"])
        bars_since_review = int(self.state["bars_processed"]) - int(self.state["last_review_bar"])

        self._roll_daily_limits()
        if not autopilot.enabled:
            return None
        if closed_trade_count < autopilot.min_closed_trades_for_review:
            return None
        if new_closed_trades < autopilot.min_new_closed_trades_for_review:
            return None
        if bars_since_review < autopilot.review_cooldown_bars:
            return None

        try:
            market = BybitFuturesAdapter(self.config.exchange).fetch_market_window(
                self.config.symbols,
                limit=self.config.exchange.market_window_bars,
            )
        except Exception as exc:  # noqa: BLE001
            review = {
                "reviewed_at": now_kst().isoformat(),
                "candidate_count": 0,
                "candidate_results": [],
                "selection": {
                    "selected": "baseline",
                    "accepted": False,
                    "reason": "review_market_fetch_failed",
                },
                "guardrails": {
                    "allowed_fields": self.config.autopilot.allowed_fields,
                    "max_auto_changes_per_day": autopilot.max_auto_changes_per_day,
                    "min_score_delta": autopilot.min_score_delta,
                    "min_profit_factor_delta": autopilot.min_profit_factor_delta,
                    "min_expectancy_delta": autopilot.min_expectancy_delta,
                },
                "applied": False,
                "review_error": str(exc),
            }
            self.state["last_review_at"] = review["reviewed_at"]
            self.state["last_review_bar"] = int(self.state["bars_processed"])
            self.state["last_review_trade_count"] = closed_trade_count
            self.persistence.append_autopilot_review(review)
            return review
        baseline_engine = PaperTradingEngine(deepcopy(self.config))
        baseline_payload = baseline_engine.run_market(market)
        baseline_analytics = baseline_payload["analytics"]
        proposal = self.optimizer.generate_candidates(self.config, baseline_engine.portfolio.closed_trades)

        candidate_results: list[dict] = []
        for candidate in proposal["candidates"]:
            engine = PaperTradingEngine(candidate["config"])
            payload = engine.run_market(market)
            analytics = payload["analytics"]
            evaluation = self.optimizer.evaluate_improvement(baseline_analytics, analytics)
            candidate_results.append(
                {
                    "name": candidate["name"],
                    "reason": candidate["reason"],
                    "change": candidate["change"],
                    "analytics": analytics,
                    "evaluation": evaluation,
                }
            )

        selection = self.optimizer.pick_best_result(baseline_analytics, candidate_results)
        review = {
            "reviewed_at": now_kst().isoformat(),
            "baseline": baseline_analytics,
            "candidate_count": len(candidate_results),
            "candidate_results": candidate_results,
            "selection": selection,
            "guardrails": {
                "allowed_fields": self.config.autopilot.allowed_fields,
                "max_auto_changes_per_day": autopilot.max_auto_changes_per_day,
                "min_score_delta": autopilot.min_score_delta,
                "min_profit_factor_delta": autopilot.min_profit_factor_delta,
                "min_expectancy_delta": autopilot.min_expectancy_delta,
            },
            "applied": False,
        }

        best_candidate = selection.get("best_candidate")
        if best_candidate and selection.get("accepted") and autopilot.auto_apply_improvements:
            if self._can_apply_change(best_candidate["change"], best_candidate["evaluation"]):
                self.optimizer.apply_change(self.config, best_candidate["change"])
                self.state["applied_changes_today"] = int(self.state["applied_changes_today"]) + 1
                self.state["applied_changes_total"] = int(self.state["applied_changes_total"]) + 1
                self.state["latest_applied_change"] = best_candidate["change"]
                self.persistence.save_effective_config(asdict(self.config))
                self.persistence.save_autopilot_policy(self._policy_payload())
                review["applied"] = True
                review["applied_change"] = best_candidate["change"]
            else:
                review["blocked_change"] = best_candidate["change"]
                review["blocked_reason"] = "approval_guardrails"

        self.state["last_review_at"] = review["reviewed_at"]
        self.state["last_review_bar"] = int(self.state["bars_processed"])
        self.state["last_review_trade_count"] = closed_trade_count
        self.persistence.append_autopilot_review(review)
        return review

    def _can_apply_change(self, change: dict, evaluation: dict) -> bool:
        autopilot = self.config.autopilot
        if change["field"] not in autopilot.allowed_fields:
            return False
        if int(self.state["applied_changes_today"]) >= autopilot.max_auto_changes_per_day:
            return False
        profit_factor_delta = round(
            evaluation["tuned_profit_factor"] - evaluation["baseline_profit_factor"],
            4,
        )
        expectancy_delta = round(
            evaluation["tuned_expectancy"] - evaluation["baseline_expectancy"],
            4,
        )
        return bool(
            evaluation["accepted"]
            and evaluation["score_delta"] >= autopilot.min_score_delta
            and (
                profit_factor_delta >= autopilot.min_profit_factor_delta
                or expectancy_delta >= autopilot.min_expectancy_delta
            )
        )

    def _roll_daily_limits(self) -> None:
        today = today_kst_iso()
        if self.state["current_day"] != today:
            self.state["current_day"] = today
            self.state["applied_changes_today"] = 0

    def _publish(self, payload: dict, force_snapshot: bool) -> None:
        enriched = dict(payload)
        published_at = now_kst().isoformat()
        enriched["runtime"] = {
            "payload_generated_at": published_at,
            "session_id": self.state["session_id"],
            "engine_started": self._engine_started,
            "stale_after_sec": 20,
        }
        enriched["autopilot"] = {
            "status": self.state["status"],
            "started_at": self.state["started_at"],
            "session_scope": "current_session",
            "session_id": self.state["session_id"],
            "payload_generated_at": published_at,
            "engine_started": self._engine_started,
            "current_mode": self.config.trading_mode,
            "last_heartbeat": self.state["last_heartbeat"],
            "last_loop_duration_sec": self.state["last_loop_duration_sec"],
            "bars_processed": self.state["bars_processed"],
            "last_review_at": self.state["last_review_at"],
            "applied_changes_today": self.state["applied_changes_today"],
            "applied_changes_total": self.state["applied_changes_total"],
            "latest_applied_change": self.state["latest_applied_change"],
            "latest_review": self.state["latest_review"],
            "allowed_fields": self.state["allowed_fields"],
            "autonomous_scope": self.state["autonomous_scope"],
            "last_error": self.state["last_error"],
            "startup_retry_count": self.state["startup_retry_count"],
            "last_retry_at": self.state["last_retry_at"],
            "next_retry_delay_sec": self.state["next_retry_delay_sec"],
        }
        self.persistence.save_dashboard_data(enriched)
        self.persistence.save_autopilot_status(enriched["autopilot"])

        now = time.time()
        if force_snapshot or now - self._last_snapshot_at >= self.config.autopilot.snapshot_interval_sec:
            self.persistence.append_runtime_snapshot(
                {
                    "timestamp": now_kst().isoformat(),
                    "portfolio": enriched["portfolio"],
                    "analytics": enriched["analytics"],
                    "autopilot": enriched["autopilot"],
                }
            )
            self._last_snapshot_at = now

    def _policy_payload(self) -> dict:
        return {
            "generated_at": now_kst().isoformat(),
            "allowed_fields": list(self.config.autopilot.allowed_fields),
            "autonomous_scope": [
                "paper_entry",
                "paper_exit",
                "manual_paper_exit",
                "approved_parameter_patch",
            ],
            "guards": {
                "max_auto_changes_per_day": self.config.autopilot.max_auto_changes_per_day,
                "min_score_delta": self.config.autopilot.min_score_delta,
                "min_profit_factor_delta": self.config.autopilot.min_profit_factor_delta,
                "min_expectancy_delta": self.config.autopilot.min_expectancy_delta,
            },
        }

    def _process_manual_actions(self) -> None:
        actions = self.persistence.load_manual_actions()
        if not actions:
            return

        adapter: BybitFuturesAdapter | None = None
        updated = False
        for action in actions:
            if action.get("status") != "pending":
                continue
            action_type = str(action.get("type") or "manual_close").strip()
            if action_type == "mode_switch":
                requested_mode = str(action.get("mode") or "").strip().lower()
                if requested_mode not in {"intraday", "scalping"}:
                    action["status"] = "error"
                    action["error"] = "invalid_mode"
                    updated = True
                    continue
                applied_mode = self.engine.switch_trading_mode(requested_mode)
                self.config = self.engine.config
                self._engine_started = False
                self.state["last_heartbeat"] = now_kst().isoformat()
                action["status"] = "done"
                action["processed_at"] = now_kst().isoformat()
                action["result"] = "mode_switch_applied_rebootstrap_pending"
                action["applied_mode"] = applied_mode
                updated = True
                continue
            symbol = action.get("symbol")
            if not symbol:
                action["status"] = "error"
                action["error"] = "missing_symbol"
                updated = True
                continue
            position = next((item for item in self.engine.portfolio.open_positions if item.symbol == symbol), None)
            if position is None:
                action["status"] = "ignored"
                action["processed_at"] = now_kst().isoformat()
                action["result"] = "position_not_found"
                updated = True
                continue
            try:
                if adapter is None:
                    adapter = BybitFuturesAdapter(self.config.exchange)
                ticker = adapter.fetch_ticker(symbol)
                exit_price = ticker["last_price"] or ticker["mark_price"]
                if not exit_price:
                    raise RuntimeError("invalid_ticker_price")
                closed = self.engine.manual_close_position(symbol, exit_price=exit_price, reason="manual_exit")
                action["status"] = "done" if closed else "ignored"
                action["processed_at"] = datetime.now().isoformat()
                action["exit_price"] = exit_price
                action["result"] = "manual_exit_executed" if closed else "position_not_found"
                self.engine._log("INFO", "manual", symbol, "manual_close_requested", {"exit_price": exit_price})  # noqa: SLF001
            except Exception as exc:  # noqa: BLE001
                fallback_price = self.engine._chart_context().get("latest_prices", {}).get(symbol)  # noqa: SLF001
                if fallback_price:
                    closed = self.engine.manual_close_position(symbol, exit_price=float(fallback_price), reason="manual_exit")
                    action["status"] = "done" if closed else "ignored"
                    action["processed_at"] = now_kst().isoformat()
                    action["exit_price"] = float(fallback_price)
                    action["result"] = "manual_exit_executed_local_price" if closed else "position_not_found"
                    action["warning"] = str(exc)
                    self.engine._log("WARN", "manual", symbol, "manual_close_local_fallback", {"exit_price": fallback_price, "error": str(exc)})  # noqa: SLF001
                else:
                    action["status"] = "error"
                    action["processed_at"] = now_kst().isoformat()
                    action["error"] = str(exc)
            updated = True

        if updated:
            self.persistence.save_manual_actions(actions)
