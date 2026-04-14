# Crypto Futures Paper Trading Engine

5분봉 기반 멀티자산 크립토 선물 페이퍼 트레이딩 엔진입니다. 단순한 매수/매도 봇이 아니라 시장 국면 판별, 방향 바이어스, 진입 스코어링, 포지션 관리, 포트폴리오 리스크 통제, 로그/분석, 운영 대시보드를 분리한 상태 기반 구조로 설계했습니다.

## 핵심 기능

- 5분봉 전용 실행 로직
- BTC/ETH + 중대형 알트 동시 처리
- 다중 포지션 동시 보유
- 포지션별 자본 배분 및 동적 레버리지
- 시장 국면 분류: bull_trend / bear_trend / range / high_volatility / event_risk / no_trade
- 진입 타입: pullback / breakout / reversal
- 리스크 우선 제어: 일일 손실 제한, 연속 손실 제한, 총 노출 제한, 그룹 노출 제한
- TP1 부분청산, 브레이크이븐 이동, TP2/트레일링/리스크 청산
- 상태 저장 및 복구
- 거래 로그, 이벤트 로그, 의사결정 로그 저장
- TradingView 실차트 대시보드 연동
- 바이비트 선물 5분봉 라이브 스냅샷 지원
- 백그라운드 운영용 autopilot 감독 계층
- 자동 개선 승인 범위/패치 이력 저장

## 주요 파일

- `paper_trading/engine.py`: 엔진 오케스트레이션
- `paper_trading/exchange_adapter.py`: 바이비트 선물 OHLCV 어댑터
- `paper_trading/risk.py`: 리스크 및 노출 통제
- `paper_trading/strategy.py`: 진입/스코어링 로직
- `paper_trading/execution.py`: 페이퍼 체결 및 포지션 수명주기
- `dashboard/index.html`: 운영 대시보드
- `dashboard/app.js`: TradingView 위젯 및 대시보드 바인딩

## 실행

```bash
python run_simulation.py
python run_simulation.py --resume
python run_live_snapshot.py
python run_realtime.py --poll-sec 15 --cycles 1
python run_autopilot.py --poll-sec 1 --cycles 0
python run_self_improve.py
start_ops.bat
```

- `run_simulation.py`: 샘플 5분봉 데이터로 초기화 후 시뮬레이션
- `run_simulation.py --resume`: 저장된 상태/로그로 대시보드와 리포트 재생성
- `run_live_snapshot.py`: 바이비트 선물 공개 5분봉으로 라이브 스냅샷 페이퍼 실행
- `run_realtime.py`: 새 5분봉이 닫힐 때마다 판단하는 실시간 페이퍼 트레이딩 루프
- `run_autopilot.py`: 실시간 루프 + 상태 스냅샷 + 자동 개선 검토 + 승인된 패치 자동 적용
- `run_self_improve.py`: 최근 손실 패턴을 보고 전략 파라미터를 조정한 뒤 전후 결과 비교

## 생성 산출물

- `output/runtime_state.json`
- `output/trades.json`
- `output/events.json`
- `output/decisions.json`
- `output/effective_config.json`
- `output/autopilot_status.json`
- `output/autopilot_policy.json`
- `output/runtime_snapshots.jsonl`
- `output/autopilot_reviews.jsonl`
- `dashboard/data.js`

## 대시보드 보기

```bash
python -m http.server 8000
```

브라우저에서 `http://localhost:8000/dashboard/index.html` 로 접속하면 됩니다.

운영을 한 번에 띄우려면 아래 배치 파일을 실행하면 됩니다.

```bash
start_ops.bat
```

종료는 아래 배치 파일을 사용하면 됩니다.

```bash
stop_ops.bat
```

## 주의

- 현재 시스템은 실제 주문 전송이 아닌 paper trading 전용입니다.
- TradingView는 실차트를 표시하지만 주문 집행은 하지 않습니다.
- 라이브 스냅샷은 공개 REST 데이터 기반이며, 완전한 실시간 WebSocket 엔진은 다음 확장 단계입니다.
- 실시간 루프는 현재 공개 REST 폴링 기반이며, 장기적으로는 WebSocket 전환이 더 적합합니다.
- autopilot은 승인된 필드만 작은 폭으로 조정하며, 성능 개선이 검증된 경우에만 자동 패치를 적용합니다.
