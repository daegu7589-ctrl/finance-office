# Finance AI 오피스

리서치 센터·자산배분/MP 본부·투자실행팀(104명)을 위한 별도 AI 오피스다. 기준은 `docs/20261219_리서치센터_자산배분_조직설계_v4.md`이다.

이 저장소의 어떤 내용도 투자 권유나 투자자문이 아니다. 인허가 경로가 확인되기 전에는 고객에게 자문을 제공하지 않는다.

## 현재 상태 (2026-12-20)
- 오피스 엔진은 claude-office와 ai-office-v2를 합친 통합 엔진을 바탕으로 한다(Jay 결정). 통합 엔진이 claude-office main에 들어간 뒤 옮겨 온다.
- `finance/safety/`: 설계안 v4 5.5절 안전장치 4개. 시험 `python3 -m unittest discover -s finance/tests -t .`
  - `sanity.py` 자료 점검 7항목(CLEAN/FLAGS/BLOCKING)
  - `risk_clamp.py` 결정적 위험 한도 클램프(줄이기만 한다), `ledger.py` 해시 사슬 장부와 정지 스위치
  - `scorecard.py` 예측 성적표(Brier, 순위 IC, 적중률·슬러깅)
  - `budget.py` 월 비용 상한 100만원, 80% 경보
- `tools/xref/`: 기준 문서의 파일·번호·절 상호참조 대조 스크립트. 사용법은 `tools/xref/README.md`
- `office-draft/agents/`: 명부 104명에서 `tools/gen_agents.py`로 만든 에이전트 정의 초안. 엔진을 옮긴 뒤 `.claude/agents/`로 들어간다.

## 설계값 주의
한도 수치(코어 40%, 위성 10%, 변동성·낙폭선, 비용 상한)는 설계 기본값(E0)이며 Jay 확정 전이다.
