from __future__ import annotations

import json

from paper_trading.config import EngineConfig
from paper_trading.engine import PaperTradingEngine
from paper_trading.optimizer import SelfOptimizer


def main() -> None:
    base_config = EngineConfig()
    baseline_engine = PaperTradingEngine(base_config)
    baseline_payload = baseline_engine.run_sample_session(reset_state=True)
    baseline_analytics = baseline_payload["analytics"]

    optimizer = SelfOptimizer()
    proposal = optimizer.generate_candidates(base_config, baseline_engine.portfolio.closed_trades)

    candidate_results: list[dict] = []
    for candidate in proposal["candidates"]:
        engine = PaperTradingEngine(candidate["config"])
        payload = engine.run_sample_session(reset_state=True)
        analytics = payload["analytics"]
        evaluation = optimizer.evaluate_improvement(baseline_analytics, analytics)
        candidate_results.append(
            {
                "name": candidate["name"],
                "reason": candidate["reason"],
                "change": candidate["change"],
                "analytics": analytics,
                "evaluation": evaluation,
                "config": candidate["config_dict"],
            }
        )

    selection = optimizer.pick_best_result(baseline_analytics, candidate_results)

    result = {
        "baseline": baseline_analytics,
        "candidate_count": len(candidate_results),
        "candidate_results": candidate_results,
        "selection": selection,
    }
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
