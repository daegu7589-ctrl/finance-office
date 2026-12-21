# Claude Code 구현 인계 (v6, 2026-11-26)

G3 점검 뒤 ARCHITECT 역할이 쓰는 문서다. 프로젝트에서 확정한 회사 정본과 에이전트 명세를 Claude Code 저장소, 운영 화면, 백엔드로 옮기는 방법과, 그 회사가 제품 소프트웨어를 만들어 고객을 유치하기까지의 구축 순서를 적는다.

## 1. 만드는 것은 두 가지다

| 구분 | 무엇인가 | 누가 쓰는가 | 언제 만드는가 |
|---|---|---|---|
| 회사 운영 시스템 | 에이전트 정의가 든 저장소, 운영 화면(Owner Console), 운영 백엔드 | Jay와 에이전트 | P4 |
| 제품 소프트웨어 | 고객이 쓰는 AI 자문 서비스와 그 백엔드 | 고객 | P5. 기획전략팀이 상품을 정의하고, 자문 팀이 알고리즘을, 기술 지원팀이 소프트웨어를 만든다 |

```
Jay ── Owner Console (웹, 휴대전화 대응)
        │  승인함 · 업무 큐 · 협의 기록 · 실행 기록 · 지표 · 정지 버튼
        ▼
     운영 백엔드 (DB + 인증 + 승인·한도·정지 로직)
        ▲
        │ 업무 행 읽기·쓰기
     Agents (Claude Code)  chief-of-staff → manager → specialist
        │                                    │
     회사 저장소 (헌장, 에이전트, 절차)        └─ 기술 지원팀이 구축 ─▶ 제품 소프트웨어 + 제품 백엔드 ◀── 고객
```

정의(에이전트가 무엇이고 무엇을 하는가)의 정본은 저장소다. 상태(지금 무슨 업무가 어디까지 갔는가)의 정본은 운영 백엔드다. Jay가 정한 거버넌스 값(승인, 한도, 정지)은 운영 백엔드가 강제한다. 고객 데이터가 드는 제품 백엔드는 운영 백엔드와 분리한다.

## 2. 확인한 Claude Code 사실 (2026-11-26, 공식 문서)

기능은 자주 바뀐다. 구현을 시작할 때 아래 출처를 다시 읽는다.

| 사실 | 출처 |
|---|---|
| 서브에이전트는 `.claude/agents/`(프로젝트)나 `~/.claude/agents/`(사용자)의 마크다운 파일로 정의하며 하위 폴더를 둘 수 있다. 필수 필드는 `name`과 `description`이다 | https://code.claude.com/docs/en/sub-agents |
| 선택 필드에는 `tools`, `disallowedTools`, `model`, `permissionMode`, `skills`, `memory`, `hooks`, `mcpServers`, `maxTurns`, `effort`, `isolation`, `background` 등이 있다. `tools`를 생략하면 쓸 수 있는 도구를 전부 물려받는다 | 같은 문서 |
| 서브에이전트는 기본값으로 주 대화 아래 세 층까지 서브에이전트를 부를 수 있다. 한도는 `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH`로 바꾸며, 특정 에이전트가 부르지 못하게 하려면 `tools`에서 `Agent`를 뺀다 | 같은 문서 |
| 동시에 실행되는 서브에이전트 수의 기본 상한은 20이다(`CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS`) | 같은 문서 |
| `claude --agent <name>`이나 `.claude/settings.json`의 `"agent"` 설정으로 서브에이전트 정의를 주 세션의 에이전트로 쓸 수 있다. 주 세션 에이전트는 `tools: Agent(a, b)`로 부를 수 있는 서브에이전트 유형을 좁힐 수 있다 | 같은 문서 |
| 서브에이전트 정의 안에서는 `Agent(...)`의 유형 목록이 무시된다. 즉 `Agent`를 받은 팀장은 어떤 서브에이전트든 부를 수 있다 | 같은 문서(별도 검증자가 인용, 착수 시 재확인) |
| `memory`를 `project`로 두면 `.claude/agent-memory/<agent-name>/`에 에이전트별 기억이 쌓인다 | 같은 문서 |
| 에이전트 팀(여러 세션을 팀장 세션이 조율)은 실험 기능이며 기본값은 꺼져 있다 | https://code.claude.com/docs/en/agent-teams |
| Claude Code의 Projects는 Pro·Max 요금제 대상 공개 베타이며 순차 배포 중이다. 스레드는 대개 클라우드 세션이고, 프로젝트 지침은 16,000자까지다. 클라우드 스레드는 저장소의 `CLAUDE.md`는 읽지만 저장소의 스킬, `.claude/settings.json`, `.mcp.json`은 읽지 않는다 | https://code.claude.com/docs/en/claude-projects |
| 일정에 따라 도는 작업은 클라우드 예약 작업으로 만든다 | https://code.claude.com/docs/en/routines |
| Agent SDK에서는 서브에이전트를 코드로 정의하거나 `.claude/agents/` 파일로 정의할 수 있다 | https://code.claude.com/docs/en/agent-sdk/subagents |

설계에 미치는 영향:

- chief-of-staff(주 세션) → 팀장 → 전문가 구조는 주 대화 아래 두 층이므로 기본 중첩 한도 안에 있다.
- 팀장에게 준 `Agent` 도구로는 보고선과 직무 분리를 강제할 수 없다. 강제는 세 가지로 한다: ① 에이전트마다 도구와 DB 자격을 좁혀, 불려 가더라도 자기 업무 밖의 자료를 읽거나 쓰지 못하게 한다 ② 돈과 자산에 닿는 검증(알고리즘 검증, 주문 대사)은 만든 에이전트가 아닌 쪽이 한다 ③ `runs`에 부른 쪽을 기록하고, 보고선 밖의 호출을 찾아내는 검사를 `tests/`에 둔다.
- 클라우드 스레드는 저장소의 설정과 스킬을 읽지 않으므로, 어디서 실행되든 지켜져야 하는 규칙은 `CLAUDE.md`에 적고, 강제해야 하는 통제는 백엔드에 둔다.
- 부서 간 협의와 투자위원회는 서브에이전트끼리 직접 대화하는 방식이 아니라, chief-of-staff가 각 팀장을 차례로 불러 문서를 주고받게 하는 방식으로 구현한다. 서브에이전트는 결과를 부른 쪽에만 돌려주기 때문이다.

착수 시 확인할 것(이 문서 작성 시점에 확인하지 못함):

| 항목 | 확인하는 이유 |
|---|---|
| 클라우드 예약 작업이 저장소의 `.claude/settings.json`, 스킬, 서브에이전트 정의를 읽는가 | 읽지 않으면 chief-of-staff 지정과 절차 연결을 다른 방법으로 해야 한다(7절) |
| 클라우드 세션에서 `.claude/agents/`의 서브에이전트 정의가 쓰이는가 | 같음 |
| 구독 요금제 실행의 사용량을 실행 단위로 읽어 올 수 있는가 | 비용·사용량 기록(G4-4)과 한도의 구현 방법이 달라진다 |
| Agent SDK의 과금 방식과 요금 | 구동 방식 B의 비용 |
| 에이전트의 쓰기 범위를 폴더 단위로 좁히는 방법(권한 규칙, 훅) | 보호 경로의 쓰기 차단(G4-7)과 부서별 쓰기 범위에 필요하다. `memory`를 켠 에이전트는 쓰기 도구가 자동으로 켜진다 |
| 같은 세션의 서브에이전트마다 DB 자격을 따로 줄 수 있는가 | 서브에이전트가 세션의 환경을 함께 쓴다면 5절의 강제 규칙 4가 성립하지 않는다. 안 되면 에이전트가 DB에 직접 붙지 않고 백엔드 함수를 거치게 하거나, 부서 단위로 세션을 나누거나, 서버 구동(B)으로 간다 |
| 훅으로 도구 호출마다 정지 값과 한도를 확인할 수 있는가 | 실행 도중의 정지와 한도 강제에 필요하다 |

요금, 요금제 한도는 이 문서에 적지 않았다. 착수 시 공식 문서에서 확인해 정본 10절에 적는다.

## 3. 저장소 뼈대

```
<company-repo>/
├─ CLAUDE.md                    회사 헌장: 사명·핵심가치, 조직 요약, 보고선, 협의 절차 요지, 기록 규칙
├─ .claude/
│  ├─ settings.json             기본 에이전트(chief-of-staff), 권한 규칙, 훅
│  ├─ agents/
│  │  ├─ chief-of-staff.md
│  │  ├─ marketing/<agent>.md
│  │  ├─ client-relations/<agent>.md
│  │  ├─ advisory/<agent>.md
│  │  ├─ strategy/<agent>.md
│  │  ├─ management-support/<agent>.md
│  │  └─ tech-support/<agent>.md
│  ├─ agent-memory/<agent-name>/    에이전트별 기억(노하우, 점검 규칙, 복기)
│  └─ skills/<procedure>/SKILL.md   절차 문서
├─ company/
│  ├─ COMPANY_STATE.md          회사 정본(프로젝트의 10번 파일)
│  ├─ DECISION_LOG.md           결정 기록(프로젝트의 11번 파일)
│  ├─ specs/<agent>.md          에이전트 명세 원문(06 양식)
│  ├─ functions/<dept>.md       부서별 기능 지도와 산출물 표
│  ├─ consultations/            부서 간 협의 기록(과제문, 초안, 의견, 최종안)
│  ├─ committee/                투자위원회 안건서, 축별 의견, 의사록, Jay의 승인
│  ├─ reports/<dept>/           부서 산출물과 팀장 보고서
│  ├─ research/                 자문 팀의 시장 원인 분석 문서(내부 문서)
│  ├─ staffing/                 담당 공백 보고와 Jay의 결정
│  └─ governance/               Jay가 채운 거버넌스 표(직접 집행 목록, 자율 등급, 한도)
├─ ops/
│  ├─ schema/                   운영 DB 마이그레이션
│  ├─ functions/                승인·한도·정지 로직
│  ├─ console/                  Owner Console 웹앱
│  └─ workers/                  서버 구동을 택한 경우의 Agent SDK 워커
├─ product/                     제품 소프트웨어(고객용 화면, 제품 백엔드)와 자문 알고리즘. P5에서 채운다
├─ scripts/                     규칙 기반 자동화, 검사 스크립트, 등록부 동기화
└─ tests/                       수용 시험, 차단 시험
```

제품 소프트웨어를 같은 저장소의 `product/`에 두는 것은 기술 지원팀의 에이전트가 회사 문서와 제품 코드를 함께 읽게 하기 위한 권고다. 반대 근거: 제품 코드가 커지면 저장소를 나누는 편이 배포와 권한 관리에 유리하다. Q4-2에서 정한다.

## 4. 조직을 Claude Code로 옮기는 대응

| 조직의 요소 | Claude Code·백엔드의 요소 |
|---|---|
| 회사 헌장, 핵심가치, 공통 규칙 | `CLAUDE.md` |
| chief-of-staff | `.claude/agents/chief-of-staff.md`, `settings.json`의 `"agent"`로 주 세션에 지정. `tools`에 `Agent` 포함 |
| 팀장 | `.claude/agents/<dept>/<dept>-manager.md`. `tools`에 `Agent` 포함 |
| 페르소나 | 각 에이전트 정의 파일 본문의 맨 앞(`12_PERSONA_GUIDE.md`) |
| 자기 개선 | 각 에이전트의 `memory: project`와 기억 폴더(`13_SELF_IMPROVEMENT.md` 6절) |
| 담당 공백 보고 | chief-of-staff와 팀장의 정의에 「맞는 전문가가 없으면 맡기지 않고 보고한다」를 적고, 보고는 5절의 `staffing_gaps` 행과 `company/staffing/` 문서로 남긴다 |
| 전문 에이전트 | `.claude/agents/<dept>/<agent>.md`. `tools`에 `Agent`를 넣지 않는다 |
| 업무 절차 | `.claude/skills/<procedure>/SKILL.md`, 에이전트의 `skills` 필드로 연결 |
| 규칙 기반 업무 | `scripts/` |
| 부서 간 협의 | chief-of-staff가 5절의 `consultations` 행을 따라 두 팀장을 차례로 부른다. 최종안은 발의 부서가 쓰고 상대 부서가 항목별 동의·부동의를 표시한다. 회차 제한은 백엔드가 센다 |
| 투자위원회 | 주간 일정으로 chief-of-staff가 `05_ADVISOR_ORG.md` 7절의 절차를 진행하고 의사록을 `committee_meetings` 행과 `company/committee/`에 남긴다. Jay의 승인 전에는 전달문 발신과 주문 업무의 실행 함수가 동작하지 않는다 |
| Jay의 거버넌스 값(자율 등급, 한도, 승인 대상) | 백엔드의 `workflows`, `approvals` 테이블과 `ops/functions/` |
| 에이전트 등록부 | `scripts/sync_registry`가 `.claude/agents/**.md`의 frontmatter를 읽어 `agents` 테이블에 맞춘다 |
| 정기 업무 | 클라우드 예약 작업 또는 백엔드의 일정 실행 |
| 창업·조직 Advisor | 저장소에 넣지 않는다. 이 프로젝트에 남는다 |

## 5. 운영 백엔드 데이터 모델 (최소)

| 테이블 | 주요 칸 | 쓰임 |
|---|---|---|
| `departments` | id, name, manager_agent, status(`designed`, `active`) | 부서와 가동 여부 |
| `agents` | name, department, kind, model_tier, status, spec_version | 등록부. 저장소에서 동기화 |
| `workflows` | id(W-xx), name, owner_agent, reviewer, autonomy_level, limits | 업무 정의와 Jay가 정한 자율 등급 |
| `tasks` | id, workflow_id, status, input_ref, output_ref, assigned_agent, created_at, due_at | 업무 큐. 업무 1건 = 행 1개 |
| `deliverables` | id, task_id, department, kind, file_ref, author_agent, reviewer_agent, review_result | 부서 산출물과 검토 결과 |
| `consultations` | id, topic, proposer_dept, counterpart_dept, round, status, draft_ref, opinion_ref, outcome_ref, decision | 부서 간 협의 기록과 회차 |
| `committee_meetings` | id, held_at, agenda_ref, opinions_ref, minutes_ref, decision(`pending`, `approved`, `revise`, `rejected`), decided_at | 투자위원회 회차와 Jay의 승인 |
| `staffing_gaps` | id, task_ref, reported_by, nearest_agent, options_ref, decision, decided_at | 담당 공백 보고와 Jay의 결정 |
| `limits` | key, value, scope(`global`, `workflow`) | Jay가 정한 한도(누적, 월, 일, 건별, 동시 실행 수) |
| `runs` | id, task_id, agent, called_by, started_at, ended_at, check_result, cost, usage, log_ref | 실행 기록. 금액이 나오지 않는 실행은 `usage`(토큰·턴·시간)를 적는다 |
| `approvals` | id, task_id, kind, requested_by, payload_ref, decision, decided_at | 승인함 |
| `cost_ledger` | date, item, amount, workflow_id | 비용 원장 |
| `kpi_daily` | date, revenue, variable_cost, tasks_total, tasks_auto, human_minutes, visitors, signups, paying_customers | 북극성 지표와 고객 유치 지표 |
| `incidents` | id, severity, workflow_id, summary, cause, action | 사고 기록 |
| `system_flags` | key, value | 전체 정지 등 |

강제 규칙(코드로 구현하고 시험으로 확인한다):

1. `system_flags`의 정지 값이 켜져 있으면 새 `runs`를 만들 수 없다.
2. Jay가 승인 대상으로 정한 행위는 해당 `approvals` 행의 `decision`이 승인일 때만 실행 함수가 동작한다.
3. `cost_ledger`의 누적·월·일 합계(또는 `runs.usage`의 합계)가 `limits`의 값을 넘으면 새 `runs`를 만들 수 없다. `limits`에 값이 없는 항목은 0으로 본다(Jay가 이 초기 동작을 확정한 경우). 이 규칙은 실행을 시작할 때만 작동하므로 실행 도중의 폭주는 `maxTurns`, 실행 시간 제한, 구현할 수 있다면 훅으로 막는다.
4. 에이전트가 쓰는 DB 자격은 자기 업무의 행에만 쓸 수 있다. `approvals.decision`, `workflows.autonomy_level`, `workflows.limits`, `system_flags`는 소유자(Jay) 자격으로만 쓸 수 있다.
5. `consultations.round`가 2를 넘으면 새 회차를 만들 수 없고 `status`가 `awaiting_owner`로 바뀐다.
6. `committee_meetings.decision`이 `approved`가 아니면 그 회차에 딸린 전달문 발신과 주문 업무의 실행 함수가 동작하지 않는다.
7. `staffing_gaps`에 열린 행이 있는 업무는 어떤 에이전트에게도 배정되지 않는다.

제품 백엔드의 테이블(고객, 자문 계약, MP, 주문 안내, 이용 기록 등)은 P5에서 기획전략팀의 상품 정의에 따라 정한다.

## 6. Owner Console 화면

| 순위 | 화면 | 내용 |
|---|---|---|
| 1 | 승인함 | 대기 건, 근거 자료, 승인·기각 버튼. 휴대전화에서 한 손으로 처리 |
| 2 | 오늘 | 처리 건수, 실패, 비용, 대기 승인 수, 정지 버튼 |
| 3 | 투자위원회·협의 | 주간 투자위원회의 최적안·축별 의견·소수 의견과 승인 입력, 진행 중인 부서 간 협의와 이견 |
| 3-1 | 팀장 보고서·담당 공백 | 팀장이 올린 보고서, 담당 공백 보고와 새 에이전트 결정 입력 |
| 4 | 조직 | 부서, 에이전트, 가동 여부, 자율 등급 지정·변경 |
| 5 | 업무 큐·산출물 | 상태별 업무, 부서 산출물과 검토 결과 |
| 6 | 실행 기록 | 실행별 입력·출력·검사·비용 |
| 7 | 지표 | 월 순현금흐름, 자동화율, 주당 사람 투입 시간, 방문·가입·결제 |

첫 구축 범위는 1번과 2번으로 하고 나머지는 운영하면서 더하는 것을 권고한다. 근거는 승인과 정지가 Jay가 거버넌스를 직접 집행하는 데 필요한 최소 도구라는 점이다. 화면 범위는 Q4-3에서 확정한다.

## 7. 구동 방식

| 방식 | 내용 | 맞는 경우 | 약점 |
|---|---|---|---|
| A 세션 구동 | Jay가 여는 Claude Code 세션과 클라우드 예약 작업이 업무 큐를 읽어 처리한다 | 조사·기획·방안 설계처럼 즉시 응답이 필요 없는 업무, 건수가 적은 초기 | 고객 요청에 즉시 반응하지 못한다. 요금제 한도에 걸리면 멈춘다. 클라우드에서 도는 실행은 저장소의 `settings.json`과 스킬을 읽지 않을 수 있다 |
| B 서버 구동 | Agent SDK로 만든 워커가 웹훅과 일정에 따라 실행된다 | 고객 요청에 바로 반응해야 하는 업무, 무인 24시간 운영 | 만들고 지킬 것이 많다. 비용 구조를 따로 확인해야 한다 |

구동 방식 A를 클라우드에서 돌릴 때의 대비: chief-of-staff의 역할 규칙과 반드시 지킬 절차의 요지를 `CLAUDE.md`에 싣고, 절차 스킬은 계정에서 켜 두며, 실행 지시문에 「chief-of-staff로서 `company/` 문서를 읽고 시작한다」를 적는다. Jay의 컴퓨터에서 도는 세션은 저장소 설정을 그대로 읽는다.

권고: 1차 가동 부서(기획전략팀, 마케팅 팀)의 업무는 조사와 문서 작성이므로 A로 시작한다. 제품 소프트웨어 자체는 에이전트 구동과 무관하게 일반 웹 서비스로 호스팅한다. 고객 응대처럼 즉시 반응이 필요한 회사 업무가 생기면 그 업무부터 B로 옮긴다. 어느 쪽인지는 Q4-1에서 정한다.

세션을 나누는 방식(Q4-1에서 함께 정한다):

| 방식 | 구조 | 달라지는 점 |
|---|---|---|
| 한 세션 | chief-of-staff가 주 세션, 팀장이 그 서브에이전트, 전문가가 팀장의 서브에이전트(두 층) | 관리가 단순하다. 전문가의 결과가 팀장을 거쳐 올라오므로 전달이 두 번 일어나고, 호출마다 맥락을 새로 읽는다 |
| 부서별 세션(권고) | 부서마다 세션을 따로 열어 팀장이 그 세션의 주 에이전트(`claude --agent <dept>-manager`), 전문가는 팀장의 서브에이전트(한 층) | 팀장이 부서의 맥락을 계속 쥐고 전달이 한 번으로 준다. 부서가 동시에 돈다. 부서 사이의 전달은 업무 큐와 문서로 하고, 투자위원회와 협의는 chief-of-staff 세션이 진행한다 |

전문가를 서브에이전트로 둔다고 그 전문가의 산출물 품질이 떨어지지는 않는다. 정의 파일(페르소나, 도구, 기억)이 같으면 같은 일을 한다. 달라지는 것은 ① 호출될 때마다 맥락이 비어 있어 필요한 것을 파일과 기억 폴더에서 다시 읽는다 ② 결과가 부른 쪽에만 돌아가므로 전문가끼리 직접 협업하지 못한다 ③ 층이 하나 늘 때마다 호출 비용과 전달 손실이 는다는 세 가지다. 그래서 산출물은 요약이 아니라 파일로 남기고 팀장이 파일을 읽게 한다.

기술 구성의 기본 후보는 GitHub(저장소), Supabase(DB·인증), Cloudflare(화면·함수 호스팅)다. 이미 쓰는 계정을 활용하되 회사용 프로젝트는 새로 만들고, 운영 백엔드와 제품 백엔드는 프로젝트를 따로 둔다. 후보일 뿐이며 P4에서 비용과 함께 확정한다.

## 8. 인계 묶음

「구현 인계」 명령을 받으면 G3 점검 결과를 확인한 뒤 아래 파일을 낸다.

| 파일 | 내용 | 원천 |
|---|---|---|
| `CLAUDE.md` | 회사 헌장 | 정본 1·2·4·7절 |
| `company/COMPANY_STATE.md` | 정본 최신판 | `10_COMPANY_STATE` |
| `company/DECISION_LOG.md` | 결정 기록 | `11_DECISION_LOG` |
| `company/functions/<dept>.md` | 부서별 기능 지도와 산출물 표 | 정본 5·8절 |
| `company/specs/<agent>.md` | 에이전트 구성 명세 전부(페르소나 포함) | P3 산출물 |
| `.claude/skills/<procedure>/SKILL.md` | 공통 절차 초안(담당 공백 보고, 복기, 팀장 보고서, 협의, 투자위원회) | `05_ADVISOR_ORG.md`, `13_SELF_IMPROVEMENT.md` |
| `.claude/settings.json` 초안 | 기본 에이전트, 보호 경로의 쓰기 차단 규칙 | `07_GOVERNANCE.md` 9절 |
| `.claude/agents/**.md` | 서브에이전트 파일 초안 | 명세에서 변환(`06_AGENT_SPEC_TEMPLATE.md` 4절) |
| `company/governance/tables.md` | Jay가 채운 거버넌스 표 | 정본 9절 |
| `BUILD_PLAN.md` | 9절의 구축 순서와 수용 시험 | 이 문서 |

## 9. 구축 순서와 수용 시험

P4 — 회사 운영 시스템:

| 순서 | 만드는 것 | 수용 시험 |
|---|---|---|
| 1 | 저장소와 인계 묶음 배치, `sync_registry` | 등록부의 에이전트 수가 파일 수와 같다 |
| 2 | 운영 DB 스키마와 5절의 강제 규칙 7개, 보호 경로의 쓰기 차단 | 규칙마다 차단 시험이 실패 사례에서 실제로 막는다 |
| 3 | 승인함과 정지 버튼(Console 1·2번 화면) | 승인 전 실행이 막히고, 정지 뒤 새 실행이 생기지 않는다 |
| 4 | 시험 업무 1건을 끝까지(조사 의뢰 → 보고서 → 완료 검사 → 검토 → 기록) | 산출물을 열어 확인, `runs`·`deliverables`에 행이 있다 |
| 5 | 1차 가동 부서의 에이전트 전부와 부서 간 협의 흐름, 담당 공백 보고 | 시험 안건 1건이 초안 → 의견 → 수정 → 최종안까지 간다. 3회차는 막힌다. 맞는 전문가가 없는 시험 과제가 보고로 올라온다 |
| 6 | G4 판정 | `02_ROADMAP_GATES.md`의 G4 조건 전부 |

P5 — 가동과 제품:

| 순서 | 하는 것 | 확인 |
|---|---|---|
| 7 | 각 부서의 전문가와 팀장이 자기 부서의 세부 업무와 산출물을 설계해 Jay에게 보고한다 | 정본 8절, 팀장 보고서(G5-7) |
| 8 | 마케팅 팀과 기획전략팀에 첫 과제(Q5-1)를 준다. 팀장이 업무를 설계하고 전문가가 조사·설계하며 두 팀이 협의한다 | 조사 보고서와 마케팅 방안, 협의 기록, Jay의 승인(G5-1, G5-2) |
| 9 | 자문 팀이 자문 알고리즘을 만들고 검증하며, 기술 지원팀이 제품 소프트웨어와 제품 백엔드를 만든다. 주간 투자위원회를 시험 운영한다 | 알고리즘 검증 기준 통과, 가입 → 핵심 기능 → 데이터 저장의 시험 통과(G5-3) |
| 10 | 측정 체계(방문, 가입, 결제 기록) | `kpi_daily`의 값이 원자료 합계와 일치 |
| 11 | 고객 유치 전 법규 항목 처리(G5-4), 마케팅 방안 실행 | 첫 고객(G5-6) |

한 번에 전부 만들지 않는다. 4번에서 업무 하나가 끝까지 돌아가는 것을 본 뒤에 넓힌다.

## 10. Claude Code에 처음 줄 지시문 (틀)

```
이 저장소는 1인 회사 <company-name>의 운영 시스템이다. company/ 폴더의 문서가 설계의 정본이다.

먼저 읽을 것: CLAUDE.md, company/COMPANY_STATE.md, company/governance/tables.md, BUILD_PLAN.md

할 일: BUILD_PLAN.md의 순서 1~3까지만 진행한다.
- 순서마다 수용 시험을 코드로 만들고, 통과해서는 안 되는 사례로 시험이 실제로 실패하는지 먼저 확인한다.
- 비밀값은 코드와 문서에 넣지 않는다. 필요한 값의 이름만 .env.example에 적는다.
- 계정 개설, 결제 수단 등록, 외부 발신, 배포는 하지 않는다. 필요한 시점에 무엇이 필요한지 적고 멈춘다.
- 문서와 구현이 어긋나면 구현을 문서에 맞추지 말고 어긋난 곳을 보고한다.

끝나면: 순서별 시험 결과(통과·실패·미확인), 만든 파일 목록, Jay가 직접 해야 하는 설정을 보고한다.
```
