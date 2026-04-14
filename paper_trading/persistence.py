from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from .models import DecisionLog, EventLog, PortfolioState, Position, TradeLog


class PersistenceLayer:
    SNAPSHOT_ROTATE_BYTES = 100 * 1024 * 1024
    REVIEW_ROTATE_BYTES = 25 * 1024 * 1024

    def __init__(self, output_dir: str) -> None:
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def save_state(self, portfolio: PortfolioState) -> None:
        path = self.output_dir / "runtime_state.json"
        self._write_json(path, portfolio.to_dict())

    def save_trades(self, trades: list[TradeLog]) -> None:
        path = self.output_dir / "trades.json"
        self._write_json(path, [asdict(trade) for trade in trades])

    def save_events(self, events: list[EventLog]) -> None:
        path = self.output_dir / "events.json"
        self._write_json(path, [asdict(event) for event in events])

    def save_decisions(self, decisions: list[DecisionLog]) -> None:
        path = self.output_dir / "decisions.json"
        self._write_json(path, [asdict(decision) for decision in decisions])

    def save_dashboard_data(self, payload: dict) -> None:
        dashboard_dir = Path("dashboard")
        dashboard_dir.mkdir(parents=True, exist_ok=True)
        path = dashboard_dir / "data.js"
        self._write_text(path, "window.__PAPER_TRADING_STATE__ = " + json.dumps(payload, indent=2) + ";")

    def save_autopilot_status(self, payload: dict) -> None:
        path = self.output_dir / "autopilot_status.json"
        self._write_json(path, payload)

    def load_autopilot_status(self) -> dict:
        path = self.output_dir / "autopilot_status.json"
        if not path.exists():
            return {}
        return json.loads(path.read_text(encoding="utf-8"))

    def save_effective_config(self, payload: dict) -> None:
        path = self.output_dir / "effective_config.json"
        self._write_json(path, payload)

    def load_effective_config(self) -> dict:
        path = self.output_dir / "effective_config.json"
        if not path.exists():
            return {}
        return json.loads(path.read_text(encoding="utf-8"))

    def save_autopilot_policy(self, payload: dict) -> None:
        path = self.output_dir / "autopilot_policy.json"
        self._write_json(path, payload)

    def clear_runtime_outputs(self) -> None:
        runtime_files = [
            self.output_dir / "runtime_state.json",
            self.output_dir / "trades.json",
            self.output_dir / "events.json",
            self.output_dir / "decisions.json",
            self.output_dir / "autopilot_status.json",
            self.output_dir / "manual_actions.json",
            Path("dashboard") / "data.js",
        ]
        for path in runtime_files:
            try:
                path.unlink(missing_ok=True)
            except PermissionError:
                # If another process or viewer is briefly holding the file, do
                # not fail the entire engine startup.
                pass

    def append_runtime_snapshot(self, payload: dict) -> None:
        path = self.output_dir / "runtime_snapshots.jsonl"
        self._rotate_jsonl_if_needed(path, self.SNAPSHOT_ROTATE_BYTES)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload) + "\n")

    def append_autopilot_review(self, payload: dict) -> None:
        path = self.output_dir / "autopilot_reviews.jsonl"
        self._rotate_jsonl_if_needed(path, self.REVIEW_ROTATE_BYTES)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload) + "\n")

    def load_manual_actions(self) -> list[dict]:
        path = self.output_dir / "manual_actions.json"
        if not path.exists():
            return []
        raw = self._read_json(path)
        if not isinstance(raw, list):
            return []
        return raw

    def save_manual_actions(self, payload: list[dict]) -> None:
        path = self.output_dir / "manual_actions.json"
        self._write_json(path, payload)

    def load_state(self) -> PortfolioState | None:
        path = self.output_dir / "runtime_state.json"
        if not path.exists():
            return None
        raw = self._read_json(path)
        if not raw:
            return None
        return PortfolioState(
            timestamp=raw["timestamp"],
            total_balance=raw["total_balance"],
            cash_balance=raw["cash_balance"],
            unrealized_pnl=raw["unrealized_pnl"],
            realized_pnl=raw["realized_pnl"],
            daily_pnl=raw["daily_pnl"],
            open_positions=[self._hydrate_position(item) for item in raw.get("open_positions", [])],
            closed_trades=[TradeLog(**item) for item in raw.get("closed_trades", [])],
            system_state=raw["system_state"],
            market_state=raw["market_state"],
            candidate_rankings=raw.get("candidate_rankings", []),
            consecutive_losses=raw.get("consecutive_losses", 0),
            last_processed_day=raw.get("last_processed_day", ""),
            total_trades_executed=raw.get("total_trades_executed", 0),
        )

    def load_trades(self) -> list[TradeLog]:
        path = self.output_dir / "trades.json"
        if not path.exists():
            return []
        raw = self._read_json(path)
        if not isinstance(raw, list):
            return []
        return [TradeLog(**item) for item in raw]

    def load_events(self) -> list[EventLog]:
        path = self.output_dir / "events.json"
        if not path.exists():
            return []
        raw = self._read_json(path)
        if not isinstance(raw, list):
            return []
        return [EventLog(**item) for item in raw]

    def load_decisions(self) -> list[DecisionLog]:
        path = self.output_dir / "decisions.json"
        if not path.exists():
            return []
        raw = self._read_json(path)
        if not isinstance(raw, list):
            return []
        return [DecisionLog(**item) for item in raw]

    def _hydrate_position(self, item: dict) -> Position:
        payload = dict(item)
        payload.setdefault("initial_position_size", payload.get("position_size", 0.0))
        payload.setdefault("initial_allocated_capital", payload.get("allocated_capital", 0.0))
        payload.setdefault("tp1_hit", False)
        return Position(**payload)

    def _read_json(self, path: Path):
        try:
            text = path.read_text(encoding="utf-8").strip()
            if not text:
                return None
            return json.loads(text)
        except json.JSONDecodeError:
            return None

    def _write_json(self, path: Path, payload) -> None:
        self._write_text(path, json.dumps(payload, indent=2))

    def _write_text(self, path: Path, text: str) -> None:
        temp_path = path.with_suffix(path.suffix + ".tmp")
        temp_path.write_text(text, encoding="utf-8")
        try:
            temp_path.replace(path)
        except PermissionError:
            try:
                path.write_text(text, encoding="utf-8")
            except PermissionError:
                pass
            try:
                temp_path.unlink(missing_ok=True)
            except PermissionError:
                pass

    def _rotate_jsonl_if_needed(self, path: Path, limit_bytes: int) -> None:
        if not path.exists():
            return
        try:
            if path.stat().st_size < limit_bytes:
                return
        except OSError:
            return

        archive_dir = self.output_dir / "archive"
        archive_dir.mkdir(parents=True, exist_ok=True)
        rotated_name = f"{path.stem}-{datetime.now().strftime('%Y%m%d-%H%M%S')}{path.suffix}"
        rotated_path = archive_dir / rotated_name
        try:
            path.replace(rotated_path)
        except OSError:
            # If rotation fails, keep running rather than blocking the engine.
            return
