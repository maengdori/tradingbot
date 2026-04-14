from __future__ import annotations

from dataclasses import asdict
from statistics import mean

from .models import DecisionLog, EventLog, PortfolioState, TradeLog


class AnalyticsLayer:
    def performance_summary(self, trades: list[TradeLog]) -> dict:
        if not trades:
            return {
                "trade_count": 0,
                "win_rate": 0.0,
                "avg_pnl": 0.0,
                "avg_score": 0.0,
                "score_buckets": {},
                "profit_factor": 0.0,
                "expectancy": 0.0,
            }

        wins = [trade for trade in trades if trade.pnl > 0]
        losses = [trade for trade in trades if trade.pnl < 0]
        manual_exits = [trade for trade in trades if trade.exit_reason == "manual_exit"]
        strategy_exits = [trade for trade in trades if trade.exit_reason != "manual_exit"]
        score_buckets = {
            "strong_80_plus": len([trade for trade in trades if trade.score >= 80]),
            "normal_60_79": len([trade for trade in trades if 60 <= trade.score < 80]),
            "weak_below_60": len([trade for trade in trades if trade.score < 60]),
        }
        gross_profit = sum(trade.pnl for trade in wins)
        gross_loss = abs(sum(trade.pnl for trade in losses))
        profit_factor = None
        if gross_loss > 0:
            profit_factor = round(gross_profit / gross_loss, 2)
        elif gross_profit > 0:
            profit_factor = None
        return {
            "trade_count": len(trades),
            "strategy_trade_count": len(strategy_exits),
            "manual_exit_count": len(manual_exits),
            "win_rate": round(len(wins) / len(trades) * 100, 2),
            "avg_pnl": round(mean(trade.pnl for trade in trades), 2),
            "avg_score": round(mean(trade.score for trade in trades), 2),
            "score_buckets": score_buckets,
            "exit_reason_distribution": self._distribution([trade.exit_reason for trade in trades]),
            "profit_factor": profit_factor,
            "expectancy": round(sum(trade.pnl for trade in trades) / len(trades), 2),
            "best_trade": round(max(trade.pnl for trade in trades), 2),
            "worst_trade": round(min(trade.pnl for trade in trades), 2),
            "avg_mfe": round(mean(trade.mfe for trade in trades), 2),
            "avg_mae": round(mean(trade.mae for trade in trades), 2),
            "loss_cause_distribution": self._distribution(
                [trade.loss_analysis.get("primary_cause", "unknown") for trade in losses]
            ),
            "loss_tag_distribution": self._distribution(
                [
                    tag
                    for trade in losses
                    for tag in trade.loss_analysis.get("tags", [])
                ]
            ),
            "win_cause_distribution": self._distribution(
                [trade.win_analysis.get("primary_cause", "unknown") for trade in wins]
            ),
            "win_tag_distribution": self._distribution(
                [
                    tag
                    for trade in wins
                    for tag in trade.win_analysis.get("tags", [])
                ]
            ),
            "signal_quality_distribution": self._distribution(
                [trade.signal_quality.get("label", "unknown") for trade in trades]
            ),
        }

    def decision_summary(self, decisions: list[DecisionLog]) -> dict:
        if not decisions:
            return {"total": 0, "actions": {}, "top_reasons": {}}
        reasons = [decision.reason for decision in decisions]
        return {
            "total": len(decisions),
            "actions": self._distribution([decision.action for decision in decisions]),
            "top_reasons": self._distribution(reasons[:200] if len(reasons) > 200 else reasons),
        }

    def dashboard_payload(
        self,
        portfolio: PortfolioState,
        trades: list[TradeLog],
        events: list[EventLog],
        decisions: list[DecisionLog],
        exposures: dict,
        chart_context: dict,
    ) -> dict:
        return {
            "portfolio": portfolio.to_dict(),
            "analytics": self.performance_summary(trades),
            "decision_analytics": self.decision_summary(decisions),
            "exposures": exposures,
            "chart_context": chart_context,
            "events": [asdict(event) for event in events[-100:]],
            "decisions": [asdict(decision) for decision in decisions[-100:]],
            "trade_history": [asdict(trade) for trade in trades[-50:]],
        }

    def _distribution(self, values: list[str]) -> dict[str, int]:
        bucket: dict[str, int] = {}
        for value in values:
            bucket[value] = bucket.get(value, 0) + 1
        return bucket
