from __future__ import annotations

import argparse
import json

from paper_trading.config import EngineConfig
from paper_trading.engine import PaperTradingEngine


def main() -> None:
    parser = argparse.ArgumentParser(description="Realtime 5m paper trading loop")
    parser.add_argument("--poll-sec", type=int, default=15, help="신규 5분봉 감지 폴링 주기(초)")
    parser.add_argument("--cycles", type=int, default=0, help="신규 바 처리 횟수. 0 이하면 계속 실행")
    args = parser.parse_args()

    engine = PaperTradingEngine(EngineConfig())
    payload = engine.run_realtime_loop(
        poll_interval_sec=args.poll_sec,
        max_cycles=None if args.cycles <= 0 else args.cycles,
        reset_state=True,
    )
    print(json.dumps(payload["analytics"], indent=2))


if __name__ == "__main__":
    main()
