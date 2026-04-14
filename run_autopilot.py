from __future__ import annotations

import argparse
import json

from paper_trading.autopilot import AutopilotManager
from paper_trading.config import EngineConfig


def main() -> None:
    parser = argparse.ArgumentParser(description="Autopilot paper trading supervisor")
    parser.add_argument("--poll-sec", type=int, default=1, help="실시간 폴링 주기(초)")
    parser.add_argument("--cycles", type=int, default=0, help="신규 바 처리 횟수. 0 이하면 계속 실행")
    parser.add_argument("--resume", action="store_true", help="저장 상태를 유지한 채 이어서 실행")
    parser.add_argument("--mode", choices=["intraday", "scalping"], default="intraday")
    args = parser.parse_args()

    manager = AutopilotManager(EngineConfig(trading_mode=args.mode))
    payload = manager.run_realtime(
        poll_interval_sec=args.poll_sec,
        max_cycles=None if args.cycles <= 0 else args.cycles,
        reset_state=not args.resume,
    )
    print(json.dumps(payload["analytics"], indent=2))


if __name__ == "__main__":
    main()
