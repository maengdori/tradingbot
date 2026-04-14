from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime

from paper_trading.analytics import AnalyticsLayer
from paper_trading.config import EngineConfig, build_engine_config
from paper_trading.engine import PaperTradingEngine
from paper_trading.exchange_adapter import BybitFuturesAdapter
from paper_trading.optimizer import SelfOptimizer
from paper_trading.persistence import PersistenceLayer


def main() -> None:
    persistence = PersistenceLayer("output")
    effective_config_payload = persistence.load_effective_config()
    config = build_engine_config(effective_config_payload) if effective_config_payload else EngineConfig()
    trades = persistence.load_trades()
    analytics = AnalyticsLayer()
    summary = analytics.performance_summary(trades)
    optimizer = SelfOptimizer()

    result: dict = {
        "reviewed_at": datetime.now().isoformat(),
        "trade_count": len(trades),
        "current_summary": summary,
        "candidate_count": 0,
        "candidate_results": [],
        "selection": {
            "selected": "baseline",
            "accepted": False,
        },
    }

    if not trades:
        _write_review(result)
        print(json.dumps(result, indent=2))
        return

    proposal = optimizer.generate_candidates(config, trades)
    try:
        adapter = BybitFuturesAdapter(config.exchange)
        market = adapter.fetch_market_window(config.symbols, limit=config.exchange.market_window_bars)

        baseline_engine = PaperTradingEngine(config)
        baseline_payload = baseline_engine.run_market(market)
        baseline_analytics = baseline_payload["analytics"]

        candidate_results: list[dict] = []
        for candidate in proposal["candidates"]:
            engine = PaperTradingEngine(candidate["config"])
            payload = engine.run_market(market)
            evaluation = optimizer.evaluate_improvement(baseline_analytics, payload["analytics"])
            candidate_results.append(
                {
                    "name": candidate["name"],
                    "reason": candidate["reason"],
                    "change": candidate["change"],
                    "analytics": payload["analytics"],
                    "evaluation": evaluation,
                }
            )

        selection = optimizer.pick_best_result(baseline_analytics, candidate_results)
        result = {
            "reviewed_at": datetime.now().isoformat(),
            "trade_count": len(trades),
            "current_summary": summary,
            "baseline_live_window": baseline_analytics,
            "candidate_count": len(candidate_results),
            "candidate_results": candidate_results,
            "selection": selection,
            "effective_config": asdict(config),
        }
    except Exception as exc:  # noqa: BLE001
        result = {
            "reviewed_at": datetime.now().isoformat(),
            "trade_count": len(trades),
            "current_summary": summary,
            "candidate_count": 0,
            "candidate_results": [],
            "selection": {
                "selected": "baseline",
                "accepted": False,
            },
            "effective_config": asdict(config),
            "review_error": str(exc),
        }
    _write_review(result)
    print(json.dumps(result, indent=2))


def _write_review(payload: dict) -> None:
    path = PersistenceLayer("output").output_dir / "review_cycle.json"
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
