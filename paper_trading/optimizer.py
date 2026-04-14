from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict

from .analytics import AnalyticsLayer
from .config import EngineConfig
from .models import TradeLog


class SelfOptimizer:
    def __init__(self) -> None:
        self.analytics = AnalyticsLayer()

    def generate_candidates(self, config: EngineConfig, trades: list[TradeLog]) -> dict:
        summary = self.analytics.performance_summary(trades)
        loss_tags = summary.get("loss_tag_distribution", {})
        win_tags = summary.get("win_tag_distribution", {})
        signal_quality = summary.get("signal_quality_distribution", {})
        candidates: list[dict] = []
        allowed_fields = set(config.autopilot.allowed_fields)

        if loss_tags.get("weak_volume_confirmation", 0) >= 3 and "strategy.breakout_volume_factor" in allowed_fields:
            candidates.append(
                self._single_change_candidate(
                    config,
                    "strategy.breakout_volume_factor",
                    round(min(config.strategy.breakout_volume_factor + 0.05, 1.7), 2),
                    "weak_volume_confirmation",
                )
            )
        if loss_tags.get("weak_volume_confirmation", 0) >= 3 and "strategy.pullback_volume_factor" in allowed_fields:
            candidates.append(
                self._single_change_candidate(
                    config,
                    "strategy.pullback_volume_factor",
                    round(min(config.strategy.pullback_volume_factor + 0.03, 1.5), 2),
                    "weak_volume_confirmation",
                )
            )

        if loss_tags.get("late_entry_extension", 0) >= 1 and "strategy.score_reject_threshold" in allowed_fields:
            candidates.append(
                self._single_change_candidate(
                    config,
                    "strategy.score_reject_threshold",
                    min(config.strategy.score_reject_threshold + 2, 75),
                    "late_entry_extension",
                )
            )

        if loss_tags.get("no_positive_excursion", 0) >= 2 and "risk.risk_per_trade_max" in allowed_fields:
            candidates.append(
                self._single_change_candidate(
                    config,
                    "risk.risk_per_trade_max",
                    round(max(config.risk.risk_per_trade_max - 0.001, 0.006), 4),
                    "no_positive_excursion",
                )
            )
        if loss_tags.get("no_positive_excursion", 0) >= 2 and "leverage.base_leverage" in allowed_fields:
            candidates.append(
                self._single_change_candidate(
                    config,
                    "leverage.base_leverage",
                    max(config.leverage.base_leverage - 1, config.leverage.min_leverage),
                    "no_positive_excursion",
                )
            )

        if (
            summary.get("profit_factor", 0.0) < 0.7
            and summary.get("trade_count", 0) >= 5
            and "strategy.top_candidates_per_cycle" in allowed_fields
        ):
            candidates.append(
                self._single_change_candidate(
                    config,
                    "strategy.top_candidates_per_cycle",
                    max(1, config.strategy.top_candidates_per_cycle - 1),
                    "low_profit_factor",
                )
            )

        if (
            win_tags.get("strong_volume_followthrough", 0) >= 2
            and signal_quality.get("real_signal", 0) > signal_quality.get("fake_signal", 0)
            and "leverage.base_leverage" in allowed_fields
        ):
            candidates.append(
                self._single_change_candidate(
                    config,
                    "leverage.base_leverage",
                    min(config.leverage.base_leverage + 1, config.leverage.max_leverage),
                    "reward_real_signal_strength",
                )
            )

        if (
            win_tags.get("timely_entry", 0) >= 2
            and summary.get("profit_factor", 0.0) >= 0.9
            and "strategy.score_reject_threshold" in allowed_fields
        ):
            candidates.append(
                self._single_change_candidate(
                    config,
                    "strategy.score_reject_threshold",
                    max(config.strategy.score_reject_threshold - 1, 55),
                    "allow_more_timed_entries",
                )
            )

        return {
            "summary": summary,
            "candidates": [candidate for candidate in candidates if candidate],
        }

    def evaluate_improvement(self, baseline: dict, tuned: dict) -> dict:
        baseline_pf = baseline.get("profit_factor", 0.0)
        tuned_pf = tuned.get("profit_factor", 0.0)
        baseline_exp = baseline.get("expectancy", 0.0)
        tuned_exp = tuned.get("expectancy", 0.0)
        baseline_win = baseline.get("win_rate", 0.0)
        tuned_win = tuned.get("win_rate", 0.0)

        accepted = (
            tuned_pf >= baseline_pf
            and tuned_exp >= baseline_exp
            and (tuned_pf > baseline_pf or tuned_exp > baseline_exp or tuned_win > baseline_win)
        )
        reasons: list[str] = []
        if tuned_pf > baseline_pf:
            reasons.append("profit_factor_improved")
        if tuned_exp > baseline_exp:
            reasons.append("expectancy_improved")
        if tuned_win > baseline_win:
            reasons.append("win_rate_improved")
        if not reasons:
            reasons.append("no_metric_improvement")

        return {
            "accepted": accepted,
            "reasons": reasons,
            "baseline_profit_factor": baseline_pf,
            "tuned_profit_factor": tuned_pf,
            "baseline_expectancy": baseline_exp,
            "tuned_expectancy": tuned_exp,
            "baseline_win_rate": baseline_win,
            "tuned_win_rate": tuned_win,
            "score_delta": round(self.score_metrics(tuned) - self.score_metrics(baseline), 4),
        }

    def score_metrics(self, analytics: dict) -> float:
        profit_factor = analytics.get("profit_factor", 0.0)
        expectancy = analytics.get("expectancy", 0.0)
        win_rate = analytics.get("win_rate", 0.0)
        return round((profit_factor * 10) + (expectancy / 5) + (win_rate / 20), 4)

    def pick_best_result(self, baseline: dict, candidate_results: list[dict]) -> dict:
        baseline_score = self.score_metrics(baseline)
        if not candidate_results:
            return {
                "selected": "baseline",
                "baseline_score": baseline_score,
                "best_candidate": None,
                "accepted": False,
            }

        ranked = sorted(
            candidate_results,
            key=lambda item: item["evaluation"]["score_delta"],
            reverse=True,
        )
        best = ranked[0]
        accepted = best["evaluation"]["accepted"] and self.score_metrics(best["analytics"]) >= baseline_score
        return {
            "selected": best["name"] if accepted else "baseline",
            "baseline_score": baseline_score,
            "best_candidate": best,
            "accepted": accepted,
        }

    def apply_change(self, config: EngineConfig, change: dict) -> None:
        if change["old"] == change["new"]:
            return
        self._set_field(config, change["field"], change["new"])

    def _single_change_candidate(
        self,
        config: EngineConfig,
        field_path: str,
        new_value,
        reason: str,
    ) -> dict | None:
        updated = deepcopy(config)
        old_value = self._get_field(updated, field_path)
        if old_value == new_value:
            return None
        self._set_field(updated, field_path, new_value)
        return {
            "name": field_path,
            "reason": reason,
            "change": {
                "field": field_path,
                "old": old_value,
                "new": new_value,
                "reason": reason,
            },
            "config": updated,
            "config_dict": asdict(updated),
        }

    def _get_field(self, config: EngineConfig, field_path: str):
        target = config
        for part in field_path.split("."):
            target = getattr(target, part)
        return target

    def _set_field(self, config: EngineConfig, field_path: str, value) -> None:
        target = config
        parts = field_path.split(".")
        for part in parts[:-1]:
            target = getattr(target, part)
        setattr(target, parts[-1], value)
