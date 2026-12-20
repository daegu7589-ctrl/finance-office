# 금융 프로젝트 기억 내보내기 (2026-12-20, 「AI 자문 사업 프로젝트」에서)

새 금융 프로젝트의 첫 스레드가 이 파일을 읽고 그 프로젝트의 기억에 주제별로 다시 적는다. 기억은 작업 메모이며 정본이 아니다. 경로 `/mnt/project-files/<X>`는 이 저장소의 `knowledge/<X>`로 옮겨졌다(company-docs, reports, tools/xref, repo-drafts; finance-office/drafts·reviews → knowledge/drafts·reviews).

## 프로젝트 전반
- 목적: Jay의 1인 AI 자문 회사(전 업무 자동화, 백엔드 갖춘 소프트웨어로 고객 유치). 기준 문서 00~14(10·11은 v8, 2026-11-27) = knowledge/company-docs/. 프로젝트 지침 = 00_PROJECT_INSTRUCTIONS 본문.
- 현재 단계 P0→P1. G0는 Jay가 2026-11-30 통과로 결정(조건 A·B, 정본 v9 반영 대기). 첫 아이템은 교체 가능 비교 대상. 12개월 = 2027-01-01~12-31. 인허가(Q1-12)는 사업 계획 뒤 마지막(D-027), 등록 신청 기한 2027-04-30.
- 변동 파일 10_COMPANY_STATE, 11_DECISION_LOG는 덮어쓰지 않고 _vN+1. 정본 v9 반영(D-031~D-046 초안 knowledge/drafts/11_DECISION_LOG_v9_초안.md)은 「세션 종료」 때 할 일로 남아 있다.
- 저장소: daegu7589-ctrl/ai-advisory-company(초기 회사 저장소, 지금은 크리에이터 오피스 코드가 주로 들어 있음), daegu7589-ctrl/finance-office(Finance AI 오피스, 2026-12-20 생성).
- 2026-12-14 Jay 방향 전환: 원래 프로젝트는 크리에이터 회사(나에게로떠나는여행)로 바뀌었고, 2026-12-20 Jay가 금융을 별도 프로젝트로 분리하기로 함.

## 사업 전제 (business-premises, Jay 진술 2026-11-26, E1, 정본 미반영)
- 투자자문업 집합투자증권 등 일부 단위(자기자본 1억원) 등록. 수수료 자문 자산 대비 연 0.2%. 일임 아님(고객이 MP 직접 승인). 전문인력 1명 = Jay(투자자산운용사 해당 여부·대표 겸직 미확인). 1인 기업 기준. 수수료 체계(0.2% / 연 2만원) 미확정.
- 개인 Claude 구독은 고객용 백엔드·무인 자동화 불가(약관), 고객용은 API. Yahoo·뉴스 스크래핑은 상업 이용 불가.
- 보고서 reports/20261127_G0_수익성추정_v3.md(최신, 월 운영비 33만/66만/175만원).

## G0 (g0-gate-check)
- 2026-11-27 RED_TEAM 조건부 통과(reports/20261127_G0_게이트점검_v1.md). Jay 결정: 인허가 확인은 사업 계획 뒤 마지막. RED_TEAM 이견(법령 원문 대조는 P2 전) 1회 기록, 재거론 금지.
- 2026-11-30 재점검(reports/20261130_G0_재점검_아이템비교반영_v1.md): 새 조건 A(아이템 변경 시 G0-4·자기자본 재검토) B(비교 마감 잠정 2027-01-31). Jay 결정: G0 통과.

## 상호참조 대조 (company-docs-xref)
- knowledge/tools/xref/xref.py, sec.py: `python3 -I <script> knowledge/company-docs`. 정본 새 판 뒤 다시 돌린다. 보고 reports/20261126_상호참조대조_v1.md. reports 파일명 오탐 있음.

## 팀 구성 우선·아이템 비교 (team-first-item-exploration)
- Jay(2026-11-30): 첫 아이템 AI 자문, 다른 아이템도 에이전트와 고민 → 팀 구성 먼저. 안 B 채택(기획전략팀에 venture-opportunity-analyst 추가, 26개). 정본 미반영.
- 1차 아이템 비교 reports/20261130_1차아이템비교_v1.md(H1 AI 자문 10점 최하, H2 유료 투자정보 구독 16점 1위, H3 준법 점검 SaaS 14점). Jay 결정: 2차 검증 후보 H1·H2·H3 + H2→H1 순서안.

## 리서치 센터·자산배분 조직 (research-allocation-org)
- Jay 진술(2026-12-13): 리서치(GICS별 애널리스트+RA, 지역 매크로+RA, 미국 주·한국 부) → 유니버스 → MP(인컴·자산증식) → 증권사 API 자동 매매 → 핀테크 앱. 하우스 철학 = 행동재무 + Core-Satellite. 인원 제한 없음. 모든 작업 퀀트 정량화. 직원은 실제 잡 포지션 기반 + 엣지.
- 최신 설계 reports/20261219_리서치센터_자산배분_조직설계_v4.md, 명부 reports/20261213_투자조직_명부_v2.json(104명). 팀장 12명 모두 chief-of-staff 직속.
- Jay 결정: 「종목은 리서치, 고객 MP는 ETF」(사전상담 전까지), 자문 팀 흡수 재편, 투자실행팀 신설, 섹터 44명 유지(Advisor 이견 D-040, 재검토 조건 전 되풀이 금지).

## 금융 스킬 저장소 검토 → Finance AI 오피스 (fin-skill-repos-review)
- reports/20261219_금융스킬저장소_적용검토_v1.md. Jay 결정(12-19): 핵심 4개 반영(자료 점검 7항목, 위험 한도 클램프+해시 사슬 장부, 예측 성적표, 비용 상한) = 설계안 v4 5.5절. 나머지 9개는 한국 규정 조사 뒤.
- Jay(12-19): 정본 반영 대신 별도 Finance AI 오피스. 결정(12-20): 새 비공개 저장소 finance-office, 통합 엔진(claude-office + ai-office-v2 통합, 크리에이터 프로젝트에서 진행) 바탕. 엔진은 그 병합 뒤 옮긴다.
- 위험 한도 검토(2026-12-20, knowledge/reviews/20261220_위험한도_전문가방법론_대조_v1.md): 정지선 코드가 설계와 다름(전량 현금 → 신호 동결로 고칠 것), 낙폭선 촘촘함, 재진입 규칙 없음, 코어 ETF 40% > 한국 펀드 30%, IC 최소 10종목 → 30. Jay 결정 대기.
- Jay PC에 OpenDART MCP·Alpha Vantage MCP 연결(상업 이용 조건 미확인).

## Jay 브랜딩 회사 (jay-brand-company, 참고)
- 2026-12-02 「품음」 결정(브랜드 회사 아래 AI 자문 회사가 한 축). 이후 크리에이터 회사로 전환. 설계안 원본은 크리에이터 프로젝트에 남음.
