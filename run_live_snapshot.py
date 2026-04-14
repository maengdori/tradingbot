from __future__ import annotations

import json

from paper_trading.config import EngineConfig
from paper_trading.engine import PaperTradingEngine


def main() -> None:
    engine = PaperTradingEngine(EngineConfig())
    payload = engine.run_live_snapshot(reset_state=True)
    print(json.dumps(payload["analytics"], indent=2))


if __name__ == "__main__":
    main()
