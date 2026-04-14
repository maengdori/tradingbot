from __future__ import annotations

import argparse
import json

from paper_trading.config import EngineConfig
from paper_trading.engine import PaperTradingEngine


def main() -> None:
    parser = argparse.ArgumentParser(description="Crypto futures paper trading simulation runner")
    parser.add_argument("--resume", action="store_true", help="저장된 상태를 다시 불러와 대시보드/리포트를 재생성합니다.")
    args = parser.parse_args()

    engine = PaperTradingEngine(EngineConfig())
    payload = engine.build_current_payload() if args.resume else engine.run_sample_session(reset_state=True)
    print(json.dumps(payload["analytics"], indent=2))


if __name__ == "__main__":
    main()
