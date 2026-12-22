# Finance AI 오피스

리서치 센터·자산배분/MP 본부·투자실행팀(104명)을 위한 별도 AI 오피스다. 기준은 `docs/20261220_리서치센터_자산배분_조직설계_v5.md`이다.

이 저장소의 어떤 내용도 투자 권유나 투자자문이 아니다. 인허가 경로가 확인되기 전에는 고객에게 자문을 제공하지 않는다.

## 현재 상태 (2026-12-20)
- 오피스 엔진은 claude-office와 ai-office-v2를 합친 통합 엔진을 바탕으로 한다(Jay 결정). 통합 엔진이 claude-office main에 들어간 뒤 옮겨 온다.
- `finance/safety/`: 설계안 v5 5.5절 안전장치 4개. 시험 25개는 저장소 루트에서 `python3 -m unittest discover -s finance/tests -t .`로 돌린다(표준 라이브러리만 쓴다). GitHub Actions 같은 자동 검사는 아직 없다.
  - `sanity.py` 자료 점검 7항목(CLEAN/FLAGS/BLOCKING)
  - `risk_clamp.py` 결정적 위험 한도 클램프(줄이기만 한다. 정지선은 전량 현금, 재진입은 governor가 단계로 올린다), `ledger.py` 해시 사슬 장부와 정지 스위치
  - `scorecard.py` 예측 성적표(Brier, 순위 IC, 적중률·슬러깅)
  - `budget.py` 월 비용 상한 100만원, 80% 경보
- `finance/engine/`: 조사 → 분석 → 비중 → 모의 매매를 잇는 알고리즘 v1. 규칙의 숫자는 `finance/ips/ips_v1.json`, AI 의견은 `finance/views/`에 있다. 실제 주문을 보내는 코드는 없다. 1판 결과와 사용법은 `docs/20261222_AI자산관리_알고리즘_v1.md`, 2판(가안 `ips_v2a.json`, 나안 `ips_v2b.json`)은 `docs/20261222_AI자산관리_알고리즘_v2.md`, 돈을 넣지 않는 두 모의시험은 `docs/20261222_모의시험_TEST-2026-001.md`, 인컴에서 매달 받을 돈의 비교는 `docs/20261222_인컴_v3_매달받을돈.md`, 개별 기업으로 짠 인컴 초안(`finance/engine/income_stocks.py`)은 `docs/20261222_인컴_v3_개별기업.md`, 채권 50%를 섞은 인컴 구성의 최신판(`finance/engine/income_mp.py`, `ips_v5_income_mix.json`)은 `docs/20261222_인컴_포트폴리오_v2.md`
- `tools/xref/`: 기준 문서의 파일·번호·절 상호참조 대조 스크립트. 사용법은 `tools/xref/README.md`
- `office-draft/agents/`: 명부 104명에서 `tools/gen_agents.py`로 만든 에이전트 정의 초안. 엔진을 옮긴 뒤 `.claude/agents/`로 들어간다.
- `docs/`: 설계안 v4·v5와 명부 v2. 최신은 v5다.
- `knowledge/`: 옛 프로젝트에서 옮긴 지식. 처음 읽는 순서는 `HANDOFF.md`에 있다.
  - `company-docs/` 기준 문서 00~14(10·11은 v8이 최신), `drafts/` 결정 기록 v9 초안(정본 미반영)
  - `reports/` 보고서와 역할 조사, `reviews/` 위험 한도 검토, `memory/` 프로젝트 기억 내보내기
  - `repo-drafts/` 옛 회사 저장소 README 초안
  - 문서 안의 `reports/...` 경로는 `knowledge/reports/...`를 뜻한다.

## 설계값 주의
아래 한도 수치는 모두 E0 기본값(근거 자료로 검증하지 않은 설계 출발값)이다. S4 시뮬레이션에서 다시 도출하기 전에는 확정값으로 쓰지 않는다.

| 한도 | 기본값 | 코드에 들어 있는 곳 |
|---|---|---|
| 코어 ETF 하나당 | 30% (Jay 선택 2026-12-20) | `Limits.max_core_item` |
| 투시 종목 하나당 | 10% (Jay 선택 2026-12-20) | `Limits.max_lookthrough_name` |
| 위성 상품 하나당 | 10% | `Limits.max_satellite_item` |
| 변동성 목표 | 인컴 연 8%, 자산증식 연 15% | 기본값 없음. 호출하는 쪽이 넣는다 |
| 절반 축소선 | 인컴 −8%, 자산증식 −16% | 기본값 없음. 호출하는 쪽이 넣는다 |
| 정지선(전량 현금) | 인컴 −12%, 자산증식 −25% | 기본값 없음. 호출하는 쪽이 넣는다 |
| 위성 추적오차 예산 | 연 3~6% | 기본값 없음. 호출하는 쪽이 넣는다 |
| 재진입 단계 | 0.25 | `governor(step_up)` |
| 비용 경보 비율·세션 상한 | 80%·2만원 | `budget.py` |

자료 점검 기준(`sanity.py`)과 IC 최소 종목 수 10(`scorecard.py`)도 E0이다. Jay가 고른 값도 시뮬레이션으로 확인하지 않았으므로 E0이다. 월 비용 상한 100만원만 예외로, 결정 D-024에서 온 값이다.

클램프를 부를 때 주의할 점:
- `drawdown`은 0~1 사이 양수로 넣는다(12% 하락이면 `0.12`). 음수, 1보다 큰 값, 숫자가 아닌 값은 거부한다.
- `lookthrough` 표를 넘기지 않으면 투시 종목 한도를 검사하지 않고 경보를 올린다. `require_lookthrough=True`면 거부한다.
- 표를 넘기되 어떤 상품이 표에 없으면 그 상품을 종목 하나로 보아 10%까지 줄인다.
