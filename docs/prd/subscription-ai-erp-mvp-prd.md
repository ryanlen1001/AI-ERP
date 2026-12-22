# 구독형 AI ERP MVP 제품 요구사항 정의서 (PRD)

- **문서 버전**: v1.0 (MVP)
- **작성일**: 2026-12-22
- **대상 제품**: `ai-groupware` (RYANLEN ERP) — 구독형 AI ERP 전환 1차 MVP
- **근거 문서**: [구독형 ERP 구매자·사용자가 실제로 원하는 AI 기능 시장조사 보고서](../market-research/subscription-erp-ai-needs.md)
- **수신 대상**: 제품 개발(백엔드·프론트엔드), **디자인 에이전트(차기 UI/UX 설계)**, 고객 검증(H1·H5) 담당

---

## 1. 제품 비전 및 MVP 핵심 전략

### 1.1 한 줄 정의
> 국내 **5~30인 규모 B2B 프로젝트·용역·IT·에이전시·초기 스타트업**을 위한 **회사 단위 정액 구독형 AI ERP**로, 화려한 챗봇 대신 **"영수증 자동 초안(Draft-First) · 승인 전 이상/누락 가드레일 · 프로젝트-비용-전표 원클릭 연계"**로 수기 입력과 모듈 단절을 제거한다.

### 1.2 시장조사 기반 4대 설계 원칙
시장조사 보고서([subscription-erp-ai-needs.md](../market-research/subscription-erp-ai-needs.md))의 정량 설문 및 실사용자 리뷰를 반영해 아래 4가지를 제품 헌법으로 고정한다.

1. **100% Draft-First & Human-in-the-Loop**: 재무 리더 86%(회계 실무자 94%)가 핵심 회계 판단의 완전 자율을 거부한다. AI는 **초안 채우기·위험 근거 제시**까지만 수행하고, **저장·승인·반려는 100% 사람이 클릭**한다.
2. **인라인(Inline) 업무 결합, 챗봇·서술형 리포트 배제**: 별도 AI 채팅창이나 표를 문장으로 풀어쓰는 리포트("AI Fluff") 대신, 기존 입력 모달·전표 상세·프로젝트 상세·브리핑 안에 바로 녹인다.
3. **예측 가능한 회사 단위 정액제**: 국내 중소기업의 44~69%가 도입·유지 비용과 종량제 크레딧의 예측 불가성에 저항한다. 핵심 실무 AI를 **회사 단위 월 정액 + 예측 가능한 월간 AI 호출 한도(Quota)**로 제공한다.
4. **서버 측 RBAC·감사 로그 선행**: 권한 격리와 책임소재(승인자·수정 이력)가 없는 재무 AI는 도입 자체가 불가능하다. 모든 AI 기능보다 **서버 측 권한 통제와 감사 로그**를 최우선 선결 조건으로 구현한다.

---

## 2. 기존 코드베이스 현황 진단 (있는 것 vs 없는 것)

현재 저장소(`ryanlen1001/서비스-기획` 기준, 빌드 없는 정적 HTML/CSS/Vanilla JS + Python 3 표준 라이브러리 `server.py` + SQLite `data/groupware.db`)의 실제 구현 상태는 다음과 같다.

| 영역 | 이미 구현된 것 (AS-IS) | 없는 것 / 결함 (GAP) | MVP 조치 방향 |
|---|---|---|---|
| **인증·계정·세션** | `server.py` scrypt 비밀번호 해시, 30일 세션 쿠키(`gw_session`), 로그인 실패 Rate Limit, 가입/비밀번호 초기화 요청 승인 플로우, `login.html` | 없음 (정상 동작) | 유지 |
| **회원·권한 관리** | `members.js` 3단계 등급(`master` > `admin` > `member`), `menu-permissions` / `menu-order`, `members/members.html` 본인 연락처 수정 | ① `server.py` `/api/store`가 `cost-v1`·`projects`·`receipts`의 **읽기·쓰기·삭제 권한을 검증하지 않음** (화면에서만 제한) <br>② `do_DELETE`가 업무 키 삭제 권한을 검증하지 않음 <br>③ **`admin/admin.html` 파일이 이전 커밋(`e1c4966`)에서 0바이트로 비어 있음** | **Pre-MVP 필수**: 서버 측 메뉴 권한·역할별 읽기/쓰기/삭제 및 전표 승인·프로젝트 삭제 검증 구현 + `admin/admin.html` 복원 및 AI 감사·구독 탭 추가 |
| **홈 대시보드** | `index.html`, `script.js` KPI, 월별 지출 추이·도넛 차트, 오늘의 주요 업무, 규칙 기반 `주요 이슈 브리핑`, 업무 요청, 할 일, 일정, 팀 메시지 | ① 전표·지출 이상 점검 브리핑 미연동 <br>② 팀 메시지·업무 요청에서 할 일 추출 기능 없음 | 브리핑에 사전 점검 이상/누락 요약 추가 + 메시지/업무 요청 → 할 일 추출 초안(공휴일 영업일 반영) |
| **프로젝트 관리** | `sales/sales.html` 수주 등록(`PJ-YYYY-NNNN`), 상태 파이프라인(`진행전→진행중→검수→입금대기→완료/취소`), 일괄 변경, 마감 주의 팝업, 공휴일 영업일 계산, 국세청 사업자조회, CSV | 전표(`receipts`)·비용(`cost-v1`)과의 연계 키 및 원클릭 매출전표 초안 생성 기능 없음 | `linkedReceiptId` 연계 + 프로젝트 상세에서 **"매출전표 초안 만들기"** 원클릭 전환 |
| **비용관리** | `cost/cost.html` 자금 출처, 월별 자금 흐름, 런웨이, 지출 13분류, 결제수단 4종, 적격증빙 5종(텍스트 선택), 대표 개인결제 정산, 고정비 반영, 초기 투자비 산정표, 국세청 사업자조회 | ① 실제 영수증/세금계산서 **파일 첨부 저장소 부재** <br>② OCR 자동 초안 입력 부재 <br>③ 전표관리와 데이터 단절(이중 입력) <br>④ 중복·급증 이상 탐지 없음 | 증빙 파일 업로드 + OCR 초안 + 전표 초안 연계 버튼 + 이상 경고 배지 + 승인 전표 → 비용관리 반영 수신 |
| **전표관리** | `receipt/receipt.html` 매출·매입·일반 전표(`JV-YYYY-NNNN`), 계정과목, 국세청 사업자조회, 승인/반려 워크플로우, 처리이력, CSV | ① 전표 승인/반려가 클라이언트 UI에서만 제한됨(서버 검증 부재) <br>② 증빙 첨부·OCR 초안 없음 <br>③ 승인 전 이상/누락 사전 점검 가드레일 없음 <br>④ 프로젝트·비용 연계 없음 | 서버 측 승인/반려 RBAC 강제 + 증빙 첨부/OCR 초안 + 사전 점검 경고(근거 링크) + 프로젝트/비용 양방향 연계 |
| **외부 연동** | `integrations.js`, `server.py` 공공데이터포털 프록시(`/api/holidays`, `/api/business/status`) | LLM/OCR 프록시, 교체 가능한 Provider 인터페이스, PII 마스킹, 월 호출 한도(Quota), AI 감사 로그 테이블 부재 | `ai_service.py` + `server.py` AI API 계층, Mock/Live 교체 인터페이스, `attachments` / `ai_audit_logs` / `ai_settings` 테이블 신설 |
| **준비 중 모듈** | `shell.js` 사이드바 자리표시자(`회의록`, `업무결재`, `재무관리`, `문서관리`) | 백엔드·화면 모두 미구현 | MVP 제외 (P1 이후 확장) |
| **자동화 테스트** | 없음 (빌드/린트/테스트 스크립트 부재) | 회귀 검증 수단 부재 | Python `unittest` 기반 RBAC·감사로그·OCR·사전점검·연계 테스트 스위트 추가 |

---

## 3. 초기 타깃 업종 및 페르소나

### 3.1 초기 타깃 업종 (ICP 확정)
- **1차 타깃 (Focus ICP)**: 국내 **5~30인 규모 B2B 프로젝트·용역·IT 개발·디자인/마케팅 에이전시·초기 스타트업**
  - **선정 근거**: 현재 `ai-groupware`의 핵심 자산인 **프로젝트 수주(`sales`) + 런웨이/자금·대표 개인결제 정산(`cost`) + 전표 승인(`receipt`) + 일상 협업(`index`)** 구조와 가장 높은 정합성을 가진다. 전담 회계팀 없이 대표·경영지원 1~2명·실무자가 함께 ERP를 쓴다.
- **1차 제외 업종**: 도소매 유통·제조·물류(재고·BOM·생산 원장 필수), 건설·전문 세무법인(특수 원가·세무신고 엔진 필수). 단, H1 고객 검증에서 유통/제조 수요가 압도적일 경우 별도 피벗 의사결정을 수행한다.

### 3.2 핵심 페르소나 (구매자 vs 관리자 vs 실무자)

| 구분 | 대표 / 경영자 (구매 결정권자 · `master`) | 관리팀 / 경리·PM (핵심 승인·운영자 · `admin`) | 일반 실무자 (영업·개발·운영 · `member`) |
|---|---|---|---|
| **핵심 목표** | 런웨이·남은 자금·수주/입금대기 현황을 추가 비용 부담 없이 실시간 파악 | 영수증 회수, 중복/오류 없는 전표 승인, 프로젝트↔매출전표 및 지출↔매입전표 누락 방지 | 지출 증빙 제출과 프로젝트/업무 보고를 최소 클릭으로 끝내기 |
| **주요 고통** | 불투명한 AI 크레딧 요금, AI 오판 시 세무/자금 사고, 민감 자금정보 내부 유출 우려 | 수기 이중 입력(프로젝트→전표, 비용→전표), 승인 전 휴폐업·중복·증빙 누락 육안 대조 | 계정과목·증빙 용어가 어렵고, 입력 필드가 많아 제출을 미룸 |
| **MVP 핵심 가치** | **예측 가능한 정액제**, `cost-v1` 서버 RBAC 격리, 근거 링크 기반 브리핑 | **P0-2 사전 점검 가드레일**(근거 링크), **P0-3 원클릭 연계**, AI 감사 로그 | **P0-1 영수증 첨부→AI 초안 자동 채우기**, **메시지→할 일 추출** |
| **절대 거부 요소** | 예측 불가 종량제 과금, 일반 직원에게 자금/런웨이 노출 | AI가 임의로 전표를 승인/반려하거나 근거 없이 틀린 분개 제시 | 별도 챗봇 창, 숫자 없는 서술형 요약 |

---

## 4. 구독 요금제 및 LLM 호출 한도 정책

### 4.1 회사 단위 정액 요금제 (VAT 별도 기준, 가설 — H5에서 검증)
국내 SMB 기준점(이카운트 월 4만 원, 얼마에요 월 3.4~3.9만 원, 더존 WEHAGO AI Edition 연 250만 원)을 고려해 **회사 단위 예측 가능 정액제**로 설계한다.

| 플랜 | 대상 규모 | 월 정액 (연납 15% 할인) | 포함 인원 | 월 AI 호출 한도 (OCR + 초안 추출) | 사전 점검 (규칙 기반) | 증빙 보관 용량 | 감사 로그 보관 |
|---|---|---|---|---|---|---|---|
| **Free / Trial** | 파일럿·초기 체험 (14일 또는 소규모) | **0원** | 최대 5명 | 월 **30회** | 무제한 (기본 포함) | 200MB | 30일 |
| **Starter (MVP 주력)** | 5~15인 스타트업·에이전시 | **월 59,000원** (연납 월 50,000원) | 최대 15명 | 월 **300회** (OCR + 할일/초안 통합) | 무제한 (기본 포함) | 5GB | 1년 |
| **Growth** | 15~30인 성장 프로젝트 조직 | **월 99,000원** (연납 월 84,000원) | 최대 30명 | 월 **1,000회** | 무제한 (기본 포함) | 20GB | 3년 |
| **Pro (향후 P1)** | 30인+ / P1 Q&A·다조직 | **월 179,000원** | 무제한 | 월 **3,000회** + 추가 팩 선택 | 무제한 | 100GB | 5년 |

### 4.2 LLM·OCR 호출 한도 및 원가 통제 정책
1. **원가율 목표**: 유료 플랜 ARPU 대비 **AI API 원가율 15% 이하** 유지.
   - Starter(월 59,000원) 기준 허용 AI 원가 상한 ≈ 월 8,850원.
   - 경량 멀티모달/OCR 모델 1회 평균 단가를 약 10~25원 수준으로 설계 시, 월 300회 기준 최대 3,000~7,500원(원가율 5~13%)으로 15% 이하 유지 가능.
2. **호출 차감 기준**:
   - **차감 대상(Quota 적용)**: `POST /api/ai/ocr-draft` (증빙 OCR·구조화 초안), `POST /api/ai/extract-todo` (텍스트 → 할 일 초안 추출).
   - **무료 포함(Quota 미차감)**: `POST /api/ai/precheck` (규칙 기반 중복/급증/증빙누락/휴폐업 사전 점검) — 관리자가 승인 전 부담 없이 매번 점검할 수 있도록 무제한 제공.
   - **결정론적 연계(Quota 미차감)**: 프로젝트→매출전표, 지출→매입전표 1클릭 필드 매핑.
3. **한도 도달 및 임계치 동작**:
   - 월 사용량 **80%** 도달 시 관리자 배너 및 상태 응답에 경고 표시.
   - **100% 도달 시**: AI 호출 API는 `429 Too Many Requests`와 리셋 일자(매월 1일 00:00 KST)를 반환하며, **기존 수기 입력·파일 첨부·규칙 기반 사전 점검·모듈 연계 기능은 중단 없이 100% 정상 동작**한다. (AI 한도 초과가 ERP 업무 마비로 이어지지 않음)
   - `ai_audit_logs`에 `status = "blocked_quota"`로 기록해 업그레이드 수요를 측정한다.
4. **외부 AI 데이터 보안 및 고지 정책**:
   - 외부 LLM/OCR API 키(`GW_AI_API_KEY`) 미설정 시 서버는 자동으로 **로컬 Mock 추출기(`provider: "mock"`)**로 동작하며, 화면에 `시뮬레이션(Mock)` 배지를 명확히 표시한다.
   - 외부 API 전송 전 `mask_pii()`를 통해 **주민등록번호·휴대전화·이메일·계좌번호 패턴을 자동 마스킹**한다.
   - 외부 AI 연동 활성화 전 마스터가 **외부 AI 처리 동의(학습 미사용·Zero Data Retention 기준 고지)**를 명시적으로 켜도록 `ai_settings.externalConsent` 스위치를 둔다.
   - 고지 문구 예시: *"업로드한 증빙과 텍스트는 초안 추출 목적에만 사용되며, 민감 개인정보는 전송 전 자동 마스킹됩니다. AI 모델 학습에 사용되지 않는 API 정책(Zero Data Retention)을 기준으로 연동하며, 모든 결과는 담당자 확인 후 저장됩니다."*

---

## 5. 서버 측 RBAC 및 감사 로그 설계 (Pre-MVP 선결 과제)

### 5.1 서버 측 RBAC 권한 매트릭스 (`server.py` 강제)
클라이언트(`members.js`)의 화면 숨김에만 의존하던 구조를 종료하고, 서버가 세션의 `member_id` → `role`(`master`, `admin`, `member`) 및 `ai-groupware-menu-permissions`를 직접 조회해 모든 API를 통제한다.

| 리소스 / API | `master` | `admin` | `member` | 서버 강제 규칙 |
|---|---|---|---|---|
| `GET /api/store` | 허용 키 전체 | 허용 메뉴 키만 | 허용 메뉴 키만 (`cost-v1` **응답 제외**) | `can_access(member_id, menu_id)` 불만족 키는 응답 JSON에서 완전 제거 |
| `PUT/DELETE /api/store/ai-groupware-cost-v1` | 허용 | `cost` 권한 시 허용 | **403 차단** (기본) | `cost` 메뉴 권한 필수 |
| `PUT/DELETE /api/store/ai-groupware-projects` | 허용 | 허용 | 등록/수정 허용, **삭제 403 차단** | `sales` 권한 필수; `member`가 기존 프로젝트 ID를 제거하려 하면 403 |
| `PUT/DELETE /api/store/ai-groupware-receipts` | 허용 | 허용 | **본인 `pending` 등록·수정·삭제만 허용** | `member`가 신규 전표를 `approved`/`rejected`로 생성, 기존 전표 `status` 변경, 승인된 전표 수정·삭제, 타인 전표 삭제 시 **403 차단** |
| `PUT/DELETE /api/store/ai-groupware-menu-permissions`, `menu-order` | 허용 | 403 | 403 | 마스터 전용 |
| `PUT/DELETE /api/store/ai-groupware-members` | 허용 | 허용 | 403 | 마스터·관리자 전용 |
| `PUT/DELETE /api/store/ai-groupware-profile-<id>` | 본인만 | 본인만 | 본인만 | `id == member_id` 필수 |
| `POST /api/attachments`, `GET /api/attachments/<id>` | 허용 | `scope` 메뉴 권한 시 | `scope` 메뉴 권한 시 | `scope="cost"` 첨부는 `cost` 권한 없는 `member` 다운로드 **403 차단** |
| `POST /api/ai/ocr-draft` | 허용 | `scope` 메뉴 권한 시 | `scope` 메뉴 권한 시 | RBAC + 월 Quota 검증 |
| `POST /api/ai/precheck` | 허용 | 허용 메뉴 범위만 | 허용 메뉴 범위만 | `cost` 권한 없으면 비용 데이터 점검 결과 절대 미포함 |
| `GET /api/ai/audit` | 허용 | 허용 | **403 차단** | 감사 로그 열람은 관리자 이상 전용 |
| `POST /api/ai/settings` | 허용 | **403 차단** | **403 차단** | 구독 플랜·한도·외부 AI 동의는 마스터 전용 |
| 정적 파일 서빙 | 차단 목록 강화 | 차단 목록 강화 | 차단 목록 강화 | `/data`, `/*.py`, `/tests`, `/docs`, `/deploy`, `/.` 경로 **404 차단** |

### 5.2 AI 감사 로그 (`ai_audit_logs`, SQLite Append-Only)
Deloitte 조사(AI 오작동 시 책임소재 불명확 23%)에 대응해, 모든 AI 실행과 사람의 최종 확정 행위를 서버 SQLite 테이블에 영구 기록한다.

- **기록 시점 1 (AI 제안 생성)**: `POST /api/ai/ocr-draft`, `POST /api/ai/extract-todo`, `POST /api/ai/precheck` 실행 시 즉시 `ai_run_id` 발급 및 `suggested_json` 저장 (`human_verified = 0`, `status = "suggested"`).
- **기록 시점 2 (사람 확인 및 저장)**: 사용자가 초안을 검토/수정해 저장하면 클라이언트가 `POST /api/ai/audit/<run_id>/confirm`을 호출하여 `target_type`, `target_id`, `final_json`을 전달한다. 서버는 `suggested_json`과 `final_json`을 필드 단위로 비교해 `edited_fields`를 자동 산출하고, `human_verified = 1`, `verified_by = member_id`, `verified_at`, `status = "accepted" | "edited_accepted"`를 기록한다.
- **활용**: 관리자 화면(`admin/admin.html` → **AI 감사·구독** 탭)에서 실행 이력, 사람 검증 완료율, 무수정 수용률(Zero-Edit Rate), 월간 호출 잔여량을 실시간 확인한다.

---

## 6. 비용·전표 권한 플로우 확정

시장조사 인계 체크리스트 #2(비용관리 `cost`는 관리자 기본, 전표관리 `receipt`는 전 직원)에 대한 MVP 정책을 다음과 같이 확정한다.

### 6.1 확정안: "기존 두 화면 유지 + 역할별 안전한 연계 브리지"
새로운 '지출 신청' 메뉴를 별도로 늘리지 않고(재작성 최소화), 기존 `receipt`(전표관리)와 `cost`(비용관리)를 역할에 맞게 연결한다.

```text
[일반 실무자 (member)]                          [관리자 / 마스터 (admin, master)]
  │                                               │
  ├─ 1. 전표관리(receipt)에서 증빙 첨부             │
  │     → AI OCR 초안 자동 채우기                   │
  │     → 내용 검토/수정 후 [등록] (status=pending) │
  │     (※ cost-v1 접근 불가, 승인 불가)            │
  │                                               ├─ 2. 전표관리에서 사전 점검(P0-2) 확인
  │                                               │     (중복/급증/증빙누락/휴폐업 근거 링크)
  │                                               │     → 사람이 직접 [승인] 또는 [반려]
  │                                               │
  │                                               ├─ 3. 승인된 매입/일반 전표 상세에서
  │                                               │     [비용관리에 반영] 원클릭
  │                                               │     → cost.html 지출 모달 프리필 + linkedReceiptId
  │                                               │     → 검토 후 저장 (런웨이/월별 지출 반영)
  │                                               │
  │                                               └─ (역방향) 비용관리(cost)에서 직접 입력한 지출
  │                                                     → 행의 [전표 초안] 원클릭
  │                                                     → receipt.html 전표 모달 프리필 + linkedExpenseId
  │                                                     → 검토 후 등록/승인
```

### 6.2 중복 연계 방지 규칙
- `receipt`에 `linkedExpenseId`가 이미 존재하면 **"비용관리 반영됨"** 배지와 이동 링크를 표시하고 중복 반영 버튼을 숨긴다.
- `cost.expenses` 항목에 `linkedReceiptId`가 이미 존재하면 **"전표 연결됨 (JV-YYYY-NNNN)"** 링크를 표시한다.
- `sales.projects` 항목에 `linkedReceiptId`가 이미 존재하면 **"매출전표 연결됨 (JV-YYYY-NNNN)"** 링크를 표시하고, 추가 분할 청구가 필요한 경우에만 확인 후 새 초안을 생성하도록 안내한다.

---

## 7. MVP P0 3대 기능 상세 명세

### 7.1 P0-1: 증빙 OCR 자동 초안과 사람 승인
- **대상 화면**: `cost/cost.html`(지출 입력·수정 모달), `receipt/receipt.html`(전표 등록·수정 모달)
- **지원 입력**: JPG, PNG, WEBP, PDF, TXT(테스트/전자문서 텍스트용), 최대 **5MB**
- **실행 흐름**:
  1. 사용자가 모달 상단의 **증빙 첨부 & AI 초안 채우기** 영역에서 파일을 선택하거나 업로드한다.
  2. 클라이언트가 `POST /api/ai/ocr-draft` 호출 (파일 자동 저장 → `attachmentId` 발급 + OCR/구조화 추출 수행).
  3. 추출 결과에 **10자리 사업자등록번호(`bizNo`)**가 포함되고 서버에 공공데이터포털 인증키가 설정되어 있으면, 서버가 기존 **국세청 사업자등록 상태조회(`lookup_business`)**를 자동 결합해 `bizCheck`까지 함께 반환한다.
  4. 모달 입력 필드에 추출값 프리필:
     - 공통: 날짜(`date`), 금액(`amount`, 공급가/부가세 분리 메모 포함), 거래처(`partner`/`vendor`), 사업자번호(`bizNo` + 정상/휴폐업 배지), 적요/내용(`summary`/`item`)
     - 전표(`receipt`): 구분(`purchase`/`general`/`sales`), 추천 계정과목(`account`)
     - 비용(`cost`): 추천 분류(`category` 13종), 적격증빙 유형(`evidence` 5종), 성격(`kind`: `op`/`once`/`deposit`)
  5. 모달 내 **AI 초안 안내 배너** 표시:
     - 전체 신뢰도(예: `신뢰도 88%`), 추출 모드(`Mock` 또는 `Live`), 저신뢰 필드(< 0.80) 강조, *"AI가 추출한 초안입니다. 내용을 확인·수정한 뒤 저장해 주세요."* 문구.
  6. 사용자가 확인 후 **[등록/추가]** 클릭 시 레코드에 `attachmentId`, `aiMeta` 저장 및 `POST /api/ai/audit/<aiRunId>/confirm` 호출.
- **교체 가능한 Provider 인터페이스 (`ai_service.py`)**:
  - `BaseDocumentExtractor` 추상 인터페이스 정의.
  - `MockDocumentExtractor`: 외부 API 키가 없을 때 기본 동작. 텍스트/PDF 텍스트 레이어/파일명 패턴에서 한국어 영수증·세금계산서 정보(날짜, 합계/공급가/부가세, 사업자등록번호, 상호, 품목 키워드 기반 계정/분류 추천)를 결정론적으로 파싱하며, 바이너리 이미지 단독 업로드 시에도 파일명·크기 기반의 일관된 샘플 초안을 반환(`provider: "mock"` 명시).
  - `OpenAICompatibleExtractor`: `GW_AI_API_KEY` 환경변수 설정 시 자동 활성화되는 실제 LLM/Vision API 어댑터(비밀값은 환경변수 전용, 저장소 커밋 금지).

### 7.2 P0-2: 전표·지출 이상과 누락 사전 점검 & 승인 가드레일
- **대상 화면**: `receipt/receipt.html`(목록 상단 요약 배너 · 행 경고 배지 · 상세 모달 승인 버튼 상단 가드레일), `cost/cost.html`(확인 필요 알림 · 행 경고 배지), `index.html`(`주요 이슈 브리핑`)
- **API**: `POST /api/ai/precheck` (규칙 엔진 + 경량 분석, 호출자의 RBAC 범위 내 데이터만 분석)
- **6대 점검 규칙 및 근거 제시**:

| 코드 | 심각도 | 대상 | 탐지 규칙 | 제시 근거 (Evidence Link) |
|---|---|---|---|---|
| `duplicate` | `danger` | 전표·지출 | 동일 거래처(또는 동일 사업자번호) + 동일하거나 ±5% 이내 금액 + 30일 이내 다른 레코드 존재(반려 제외) | 의심 원본 전표번호(`JV-...`) 또는 지출 항목명 클릭 링크 |
| `amount_spike` | `warning` | 전표·지출 | 동일 거래처 또는 동일 계정/분류 과거 2건 이상 평균 대비 **2.5배 이상 급증**, 또는 증빙 미첨부 500만 원 이상 고액 거래 | 과거 평균 금액 및 비교 대상 건수 |
| `missing_evidence` | `warning` | 비용·전표 | 비용관리 `evidence == "none"`, 또는 매입/일반 전표 3만 원 초과이면서 첨부파일(`attachmentId`) 및 적격증빙 정보 누락 | 해당 레코드 바로가기 및 증빙 첨부 안내 |
| `weak_evidence` | `warning` | 비용 | `evidence == "simple"`(간이영수증)이면서 금액 3만 원 초과 (증빙불비 가산세 2% 주의) | 해당 지출 항목 수정 바로가기 |
| `closed_partner` | `danger` | 전표·지출 | 국세청 조회 결과 `bizStatus`가 `02`(휴업) 또는 `03`(폐업) | 사업자번호·상태·폐업일 표시 |
| `unsettled_personal` | `info` | 비용 | `method == "personal"`(대표 개인결제) 미정산(`settled == false`) | 미정산 건수 및 합계 필터 이동 |

- **월말 마감 누락 요약(`summary`)**: 미승인 전표 건수, 증빙 미수취/미첨부 건수, 휴·폐업 거래처 건수, 중복 의심 건수, 개인결제 미정산 건수를 함께 집계.
- **절대 가드레일**: 사전 점검은 **절대로 전표를 자동 승인하거나 자동 반려하지 않는다**. 관리자가 상세 모달에서 근거를 확인하고 직접 승인/반려를 결정한다.

### 7.3 P0-3: 프로젝트-비용-전표 원클릭 연계 (+ 메시지/요청 → 할 일 추출)
1. **프로젝트 → 매출전표 초안 (`sales/sales.html` → `receipt/receipt.html`)**:
   - 프로젝트 상세 모달에 **[매출전표 초안 만들기]** 버튼 제공(취소 제외, 특히 `검수`/`입금대기`/`완료` 단계 강조).
   - 클릭 시 `sessionStorage` 핸드오프로 `receipt/receipt.html?draft=1` 이동 → 전표 등록 모달 자동 오픈 및 프리필:
     - `kind = "sales"`, `account = "용역매출"`, `partner = p.partner`, `bizNo/bizStatus` 복사, `summary = p.name + " 매출 (" + p.no + ")"`, `amount = p.amount`, `linkedProjectId = p.id`, `linkedProjectNo = p.no`.
   - 사용자가 확인 후 **[등록]** 저장 시 `receipt`에 `linkedProjectId` 저장 + `sales`의 해당 프로젝트에 `linkedReceiptId`, `linkedReceiptNo` 역연결 기록.
2. **지출 → 매입/일반전표 초안 (`cost/cost.html` → `receipt/receipt.html`)**:
   - 지출 내역 각 행에 **[전표 초안]** 버튼 제공(이미 연결된 경우 `JV-YYYY-NNNN` 링크 표시).
   - 클릭 시 비용 분류 → 전표 구분/계정과목 자동 매핑(`outsourcing` → 매입/외주용역비, `equipment` → 매입/상품매입, `welfare` → 일반/복리후생비 등), 거래처·사업자정보·금액·첨부파일(`attachmentId`)·`linkedExpenseId`를 프리필해 `receipt/receipt.html?draft=1`로 이동.
   - 전표 저장 시 지출 항목에 `linkedReceiptId`, `linkedReceiptNo` 역연결 기록.
3. **승인 전표 → 비용관리 반영 (`receipt/receipt.html` → `cost/cost.html`)**:
   - `cost` 권한이 있는 관리자/마스터가 승인된(`approved`) 매입/일반 전표 상세를 열었을 때, 아직 `linkedExpenseId`가 없으면 **[비용관리에 반영]** 버튼 표시.
   - 클릭 시 `cost/cost.html?draft=1`로 이동해 지출 입력 모달 프리필(`linkedReceiptId`, `attachmentId`, 분류 추천 포함) → 사람 확인 후 저장.
4. **팀 메시지 / 업무 요청 → 할 일 초안 추출 (`index.html`, `script.js`)**:
   - 팀 메시지 말풍선과 업무 요청 행에 **[할 일 추출]** 액션 제공.
   - `POST /api/ai/extract-todo` 호출 → 핵심 할 일 제목, 담당자 추정, 상대 날짜("내일", "모레", "금요일", "월말", "+3영업일" 등) 파싱 후 **기존 공휴일 API 캐시(`holiday_year`)로 주말·공휴일 보정**(휴무일이면 직전 영업일 제안 + 안내 문구).
   - 자동 저장하지 않고, **할 일 빠른 입력란(또는 확인 프롬프트)에 초안을 채워 사용자가 확인/수정 후 [추가]** 클릭.

---

## 8. 모듈 연계 및 AI 메타데이터 스키마

### 8.1 기존 JSON 레코드 확장 필드 (하위 호환 100% 유지)
기존 레코드 구조를 깨지 않도록 모든 신규 필드는 선택적(Optional) 속성으로 추가한다.

```json
// 1) ai-groupware-projects (항목별 추가 필드)
{
  "id": "p1",
  "no": "PJ-2026-0001",
  "linkedReceiptId": "v17",
  "linkedReceiptNo": "JV-2026-0017"
}

// 2) ai-groupware-cost-v1.expenses (항목별 추가 필드)
{
  "id": "exp-xxx",
  "attachmentId": "att-20261222-xxxx",
  "attachmentName": "tax_invoice_01.pdf",
  "linkedReceiptId": "v18",
  "linkedReceiptNo": "JV-2026-0018",
  "aiMeta": {
    "aiRunId": "airun-xxxx",
    "provider": "mock",
    "confidence": 0.91,
    "humanVerified": true,
    "verifiedBy": "m-xxxx",
    "verifiedAt": "2026-12-22T13:45:00Z"
  }
}

// 3) ai-groupware-receipts (항목별 추가 필드)
{
  "id": "v18",
  "no": "JV-2026-0018",
  "attachmentId": "att-20261222-xxxx",
  "attachmentName": "receipt_01.jpg",
  "evidence": "card",
  "linkedProjectId": "p1",
  "linkedProjectNo": "PJ-2026-0001",
  "linkedExpenseId": "exp-xxx",
  "aiMeta": {
    "aiRunId": "airun-xxxx",
    "provider": "mock",
    "confidence": 0.89,
    "humanVerified": true,
    "verifiedBy": "m-xxxx",
    "verifiedAt": "2026-12-22T13:50:00Z"
  }
}
```

### 8.2 신규 SQLite 테이블 스키마 (`server.py` `init_db`)

```sql
-- 증빙 파일 메타데이터 (실제 바이너리는 data/attachments/<stored_name>)
CREATE TABLE IF NOT EXISTS attachments (
  id TEXT PRIMARY KEY,
  original_name TEXT NOT NULL,
  stored_name TEXT NOT NULL,
  content_type TEXT NOT NULL,
  size_bytes INTEGER NOT NULL,
  sha256 TEXT NOT NULL,
  scope TEXT NOT NULL,            -- 'cost' | 'receipt'
  uploaded_by TEXT NOT NULL,
  created_at REAL NOT NULL
);

-- AI 감사 로그 (Append-only + 사람 검증 확정 업데이트)
CREATE TABLE IF NOT EXISTS ai_audit_logs (
  id TEXT PRIMARY KEY,            -- 'airun-...'
  created_at REAL NOT NULL,
  member_id TEXT NOT NULL,
  member_name TEXT NOT NULL,
  member_role TEXT NOT NULL,
  feature TEXT NOT NULL,          -- 'ocr_draft' | 'precheck' | 'extract_todo' | 'link_draft'
  provider TEXT NOT NULL,         -- 'mock' | 'live' | 'rule'
  target_type TEXT NOT NULL DEFAULT '',
  target_id TEXT NOT NULL DEFAULT '',
  attachment_id TEXT NOT NULL DEFAULT '',
  input_summary TEXT NOT NULL DEFAULT '',  -- PII 마스킹 적용
  suggested_json TEXT NOT NULL DEFAULT '{}',
  final_json TEXT NOT NULL DEFAULT '',
  edited_fields TEXT NOT NULL DEFAULT '[]',
  human_verified INTEGER NOT NULL DEFAULT 0,
  verified_by TEXT NOT NULL DEFAULT '',
  verified_at REAL,
  status TEXT NOT NULL DEFAULT 'suggested' -- 'suggested' | 'accepted' | 'edited_accepted' | 'blocked_quota'
);

-- 구독 플랜 및 월 AI 한도 설정 (단일 테넌트 서버 기준, 추후 tenant_id 확장 가능)
CREATE TABLE IF NOT EXISTS ai_settings (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  plan TEXT NOT NULL DEFAULT 'starter',      -- 'free' | 'starter' | 'growth' | 'pro'
  monthly_limit INTEGER NOT NULL DEFAULT 300,
  external_consent INTEGER NOT NULL DEFAULT 0,
  updated_at REAL NOT NULL
);
```

---

## 9. MVP 제외 범위 (Non-Goals)

| 제외 항목 | 제외 사유 | 재검토 시점 |
|---|---|---|
| **완전 자율 전표 승인·자동 이체·자동 세무신고** | 재무 리더 86% 거부, 법적·세무적 책임 리스크 | 상시 제외 (사람 최종 승인 원칙 유지) |
| **은행·법인카드·홈택스 실시간 스크래핑 직접 구축** | 공동인증서·스크래핑 유지보수·보안 규제 비용 과다 | 유료 파일럿에서 파일 업로드 한계 입증 시 전문 B2B API 제휴 검토 |
| **숫자 없는 서술형 경영 리포트·독립형 만능 챗봇** | G2·Reddit 실사용자 "AI Fluff" 최다 비판 대상 | 도입하지 않음 (P1에서 정형 쿼리 기반 근거 Q&A로 대체) |
| **재고·생산·수요예측 ML 및 급여·4대보험 신고** | 현재 원장 데이터 부재 및 1차 ICP(프로젝트/용역/스타트업) 범위 밖 | 업종 확장 의사결정 이후 |
| **외부 LLM 연동용 개방형 MCP 서버** | 멀티테넌트 격리·장기 보안 감사 완성 전 개방 시 유출 위험 | P1 보안 안정화 후 엔터프라이즈 옵션 |
| **준비 중 모듈(`회의록`, `업무결재`, `재무관리`, `문서관리`) 신규 구축** | 기존 3대 업무 모듈(`sales`·`cost`·`receipt`)의 완성도와 연계가 우선 | P0 검증 후 P1 로드맵 |
| **시각적 전면 리디자인** | 차기 단계 디자인 에이전트 전담 영역 | 다음 단계(디자인 에이전트) |

---

## 10. 화면 목록 및 사용자 흐름 (디자인 에이전트 인계 명세)

> **디자인 에이전트 참고**: 이번 MVP 코드 개선에서는 기능 동작에 필요한 **최소 UI**만 기존 디자인 토큰(`styles.css`, `agent.css`) 위에 얹었다. 차기 디자인 단계에서 아래 화면 목록, 상태(Empty/Loading/Draft/Warning/Quota-Exceeded), 그리고 핵심 흐름을 중심으로 시각적 완성도와 정보 위계를 고도화한다.

### 10.1 전체 화면 목록 (IA)

| 화면 ID | 경로 | 대상 역할 | 기존/신규 상태 | MVP AI·연계 핵심 요소 | 디자인 고도화 포인트 |
|---|---|---|---|---|---|
| **SCR-01** | `/login.html` | 비로그인 | 기존 유지 | 최초 설정, 로그인, 가입 요청, 비밀번호 초기화 요청 | 기존 유지 |
| **SCR-02** | `/index.html` | 전 직원 | 기존 개선 | ① `주요 이슈 브리핑`에 전표/지출 사전 점검 이상 요약 카드 추가(근거 이동) <br>② 팀 메시지·업무 요청 행의 **[할 일 추출]** → 할 일 입력란 초안 프리필 + 공휴일 보정 안내 | 브리핑 심각도 위계, 채팅 메시지 인라인 AI 액션(호버/컨텍스트), 공휴일 보정 칩 |
| **SCR-03** | `/sales/sales.html` | `sales` 권한자 | 기존 개선 | ① 프로젝트 상세 모달: 연결된 매출전표(`JV-...`) 배지/링크 표시 <br>② **[매출전표 초안 만들기]** 원클릭 버튼(`검수`/`입금대기`/`완료` 강조) | 상세 모달 내 연계 상태 카드, 단계 전환 시 "매출전표 바로 만들기" 넛지 UX |
| **SCR-04** | `/cost/cost.html` | `cost` 권한자 (기본 `master`·`admin`) | 기존 개선 | ① 지출 입력/수정 모달: **증빙 파일 첨부 + AI 초안 채우기** 박스(신뢰도·Mock/Live 배지·저신뢰 강조) <br>② 지출 내역 테이블: 첨부 아이콘, 이상 경고 배지, **[전표 초안]** / 연결 전표(`JV-...`) 링크 <br>③ `?draft=1` 진입 시 승인 전표 → 지출 프리필 배너 | 파일 드래그&드롭 업로드 존, 이미지/PDF 썸네일 미리보기, AI 채워진 필드 시각적 구분(하이라이트 + 신뢰도 툴팁) |
| **SCR-05** | `/receipt/receipt.html` | `receipt` 권한자 (전 직원) | 기존 개선 | ① 목록 상단: **사전 점검 요약 배너**(중복·급증·증빙누락·휴폐업 건수 필터/확인) <br>② 목록 행: 이상 경고 배지, 첨부파일 표시, 연계 배지(`PJ-...` / 비용연계) <br>③ 등록/수정 모달: **증빙 첨부 + AI 초안 채우기**, `?draft=1` 연계 배너(프로젝트/지출 원본 링크) <br>④ 상세 모달: **승인 전 사전 점검 카드(근거 레코드 링크)**, 증빙 보기 링크, AI 검증 배지, 승인 후 관리자용 **[비용관리에 반영]** 버튼 | 승인 가드레일 카드(위험도별 색상·아이콘·근거 링크), AI 초안 검토 체크리스트 느낌의 폼 디자인, 증빙 원본 사이드 프리뷰 |
| **SCR-06** | `/members/members.html` | `directory` 권한자 | 기존 유지 | 직원 연락처 디렉토리 및 본인 정보 수정 | 기존 유지 |
| **SCR-07** | `/admin/admin.html` | `master`·`admin` | **복원 + 개선** | 기존 5개 탭(회원 관리·요청·메뉴 권한·데이터·변경 이력) 복원 + **신규 6번째 탭 `AI 감사·구독`**: 현재 플랜, 월 AI 호출 잔여량 게이지, Provider 모드(`Mock`/`Live`), 외부 AI 동의 토글(마스터), AI 감사 로그 테이블(실행 시각·사용자·기능·신뢰도·수정 필드·사람 검증 여부) | 구독/Quota 게이지 카드, 80%/100% 경고 배너, 감사 로그 필터 및 Diff(제안값 vs 최종값) 뷰어 |

### 10.2 핵심 사용자 흐름 (User Flows)

#### Flow A: 증빙 첨부 → AI 초안 채우기 → 사람 확인 저장 (P0-1)
1. `[전표 등록]` 또는 `[+ 지출 입력]` 모달 열기
2. 증빙 파일(영수증 JPG/PNG 또는 세금계산서 PDF) 첨부 → **[AI 초안 채우기]** 클릭
3. 로딩 상태 → 완료 시 입력 필드에 날짜·금액·거래처·사업자번호(국세청 상태 포함)·적요·추천 계정/분류 자동 채움
4. 상단 AI 배너에 `신뢰도 · Mock/Live · 확인 필요 필드` 표시
5. 사용자가 금액/계정 확인 및 필요 시 수정 → **[등록/추가]** 클릭
6. 서버에 레코드 + `attachmentId` + `aiMeta(humanVerified: true)` 저장 및 `ai_audit_logs` 확정 기록 → 토스트 피드백
- **예외 상태**: 파일 5MB 초과 / 미지원 확장자 → 인라인 오류; 월 AI 한도 100% 초과(`429`) → 한도 초과 안내 배너 + "첨부파일은 유지되며 수기로 바로 입력할 수 있습니다" 안내.

#### Flow B: 사전 점검 확인 후 사람 승인 → 비용관리 반영 (P0-2 + 권한 플로우)
1. 관리자가 `receipt/receipt.html` 진입 → 상단 사전 점검 배너에서 `중복 의심 N건 · 증빙 미첨부 M건 · 휴폐업 K건` 확인
2. 경고 배지가 붙은 미승인 전표 클릭 → 상세 모달 오픈
3. 승인 버튼 바로 위 **사전 점검 카드**에서 위험 사유 및 근거 링크(예: `JV-2026-0008 보기`) 확인
4. 관리자가 이상 없음 확인 시 **[승인]**, 오류 시 **[반려]** 클릭 (100% 수동)
5. 승인 완료된 매입/일반 전표 상세에서 **[비용관리에 반영]** 클릭 → `cost/cost.html?draft=1`로 이동해 지출 입력 모달 프리필 → 확인 저장.

#### Flow C: 프로젝트 → 매출전표 원클릭 연계 (P0-3)
1. 영업/PM이 `sales/sales.html`에서 `검수`·`입금대기`·`완료` 프로젝트 상세 열기
2. **[매출전표 초안 만들기]** 클릭
3. `receipt/receipt.html?draft=1`로 이동, 전표 등록 모달이 프로젝트 정보로 프리필된 상태로 열림
4. 사용자가 발행일/적요/금액 확인 후 **[등록]** → 전표 저장 + 프로젝트에 `linkedReceiptNo` 자동 역연결.

#### Flow D: 팀 메시지/업무 요청 → 할 일 추출 (P0-3 보조)
1. 홈(`index.html`) 팀 메시지 또는 업무 요청 항목에서 **[할 일 추출]** 클릭
2. 서버가 제목·목표일(주말/공휴일이면 직전 영업일 보정)·긴급도 초안 반환
3. 할 일 빠른 추가 입력란에 자동 입력 + 보정 사유 토스트 안내 → 사용자가 확인 후 `Enter` 또는 **[추가]**로 저장.

---

## 11. 성공 지표 (KPI 및 계측 계획)

### 11.1 North Star Metric
- **주간 사람 검증 완료 AI/연계 처리 건수**: (P0-1 OCR 초안 저장 + P0-3 연계 전표/할 일 저장 + P0-2 사전 점검 확인 후 승인)의 조직당 주간 합계.

### 11.2 기능별 성공·가드레일 지표

| 영역 | 핵심 지표 | MVP 목표치 | 계측 소스 |
|---|---|---|---|
| **P0-1 증빙 OCR** | 건당 입력 시간 단축률 | 수기 대비 **50% 이상 단축** | 파일럿 측정 / 프론트 타이밍 로그 |
| **P0-1 증빙 OCR** | 핵심 필드(날짜·금액·사업자번호) 정확도 | **92% 이상** (Live 모델 기준) | `ai_audit_logs.edited_fields` |
| **P0-1 증빙 OCR** | 무수정/저수정 수용률(수정 필드 ≤ 1개) | **75% 이상** | `ai_audit_logs` (`status`, `edited_fields`) |
| **P0-2 사전 점검** | 유효 경고율(Precision, 관리자가 유의미 판정) | **70% 이상** (오탐 30% 미만) | 파일럿 주간 피드백 + 경고 후 수정/반려율 |
| **P0-3 모듈 연계** | 연계 초안의 실제 저장 전환율 | **65% 이상** | `linkedProjectId`/`linkedExpenseId` 생성 비율 |
| **P0-3 모듈 연계** | 완료/입금대기 프로젝트의 매출전표 연계율 | **50% 이상** | `projects` vs `receipts` 연계 비율 |
| **거버넌스/보안** | 서버 RBAC 무단 접근 차단률 | **100%** (회귀 테스트 0건 실패) | 자동화 보안 테스트 + 서버 로그 |
| **거버넌스/책임** | AI 생성 레코드의 `humanVerified` 비율 | **100%** | `ai_audit_logs.human_verified` |
| **사업성/원가** | 유료 ARPU 대비 AI API 원가율 | **15% 이하** | 월 호출 수 × 모델 단가 / ARPU |

---

## 12. H1 · H5 고객 검증 계획

개발과 병행하거나 MVP 완성 직후 4주 파일럿 전에 **H1(문제 적합성)**과 **H5(가격 수용성)**를 먼저 검증하고, 파일럿 기간 동안 H2~H4를 측정한다.

### 12.1 검증 일정 (4주 플랜)
- **1주차 (H1·H5 사전 인터뷰)**: 국내 5~30인 B2B 프로젝트/용역·IT·에이전시·초기 스타트업 **10~15개사** 모집(기업당 대표/구매자 1명 + 경리·PM/실무자 1명, 총 20~30명, 30분 반구조화 인터뷰 + 클릭 가능 MVP 시연).
- **2~4주차 (H2·H3·H4 실사용 파일럿)**: 인터뷰 참여사 중 3~5개사에 파일럿 배포(실제 영수증·세금계산서 100건 이상, 4주간 전표 승인·연계 실사용).
- **4주차 말 (H5 유료 전환 테스트)**: 파일럿 종료 기업 대상 Van Westendorp PSM 설문 재확인 및 사전 유료 전환 의향서(LOI) 수령.

### 12.2 핵심 질문 및 판정 기준 (Go / No-Go)

| 가설 | 핵심 검증 질문 / 과제 | Go 기준 | No-Go / 피벗 행동 |
|---|---|---|---|
| **H1 (초기 고객·문제 적합성)** | ① "지난달 영수증·전표·프로젝트 정산에서 가장 시간 많이 든 업무 2가지는?" <br>② "월간 수기 입력·이중 입력에 총 몇 시간 쓰시나요?" <br>③ "현재 쓰는 툴(엑셀/이카운트/경리나라/위하고)에서 가장 불편한 점은?" | 응답 기업 **70% 이상**이 "증빙/전표 입력·이중관리"를 Top-2로 지목 & **월 4시간 이상** 소요 | 세무신고·재고·급여가 압도적 1순위이면 ICP를 재조정하거나 제휴 방향 재검토 |
| **H2 (P0-1 OCR 실효성)** | 실제 영수증·세금계산서 100건 이상 업로드 → 초안 수정 후 저장까지 시간·수정 필드 수 계측 | 입력 시간 **50%↓**, 핵심필드 정확도 **92%+**, 계정 채택률 **75%+** | 정확도 미달 시 OCR 전처리/프롬프트·업종별 계정 매핑 테이블 보강 |
| **H3 (P0-2 승인 가드레일)** | 4주간 전표 승인 화면에서 뜬 경고 중 실제 오류/누락으로 수정·반려된 비율 및 알림 피로도 평가 | 유효 경고율 **70%+** | 오탐률 40% 초과 시 중복/급증 임계값(예: 2.5배→3배, 금액 허용오차 축소) 즉시 튜닝 |
| **H4 (P0-3 모듈 연계)** | 프로젝트→전표, 비용→전표, 메시지→할 일 원클릭 초안의 주간 재사용 및 저장 전환율 | 저장 전환율 **65%+**, 완료 프로젝트 전표 연계율 **50%+** | 전환율 저조 시 진입 버튼 위치·프리필 기본값 UX 개선 |
| **H5 (가격 수용성·WTP)** | ① Van Westendorp 4문항(너무 쌈/적당함/비싸지만 고려/너무 비쌈) <br>② "회사당 월 5~10만 원 정액(월 한도 포함) vs 유저당 과금+종량 크레딧" 선호 <br>③ 파일럿 종료 후 유료 구독 전환 의향(LOI) | 적정가 중앙값 **월 5~10만 원**, 정액제 선호 **70%+**, 유료 전환 의향 **30%+**, AI 원가율 **15% 이하** | WTP가 월 3만 원 미만이면 Starter 단가/한도 축소 또는 무료→유료 전환 트리거 재설계 |
