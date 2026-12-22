# 구독형 AI ERP MVP 화면 디자인 업데이트 가이드

- **작성일**: 2026-12-22
- **대상 브랜치**: `ryanlen1001/디자인` (기반 커밋: `ryanlen1001/서비스-기획` `b0a577a`)
- **근거 문서**:
  - [구독형 AI ERP MVP PRD](../prd/subscription-ai-erp-mvp-prd.md)
  - [구독형 ERP AI 기능 시장조사 보고서](../market-research/subscription-erp-ai-needs.md)
- **적용 대상**: 전 7개 화면 (`SCR-01` ~ `SCR-07`) 및 공통 스타일·셸 레이어 (`styles.css`, `agent.css`, `shell.js`, `ai-client.js`)

---

## 1. 최신 B2B SaaS · AI 업무 도구 디자인 동향 조사 및 참고 근거

특정 제품의 외형을 복제하지 않고, 2025~2026년 엔터프라이즈 B2B SaaS·재무 ERP·Human-in-the-Loop AI 도구의 검증된 UI 패턴을 조사해 RYANLEN ERP의 특성에 맞게 재구성했다.

| 영역 | 최신 B2B SaaS · AI 도구 경향 | 참고 출처 · 근거 | RYANLEN ERP 반영 방향 |
|---|---|---|---|
| **내비게이션 & 셸** | Quiet Chrome(과한 장식 제거), 적응형 다크/뉴트럴 사이드바, 섹션 그룹핑, `⌘K / Ctrl+K` 통합 명령 팔레트, 상단바 유틸리티 집약 | AdminLTE / KitBase / UXMagic 2025~2026 B2B SaaS 대시보드 가이드 | 다크 슬레이트 네이비 사이드바(`#0f172a`)와 절제된 상단바 유지 + 라이트/다크 테마 전환 버튼 추가, 모바일 드로어 접근성 개선 |
| **대시보드 & 카드 위계** | 비대칭/모듈형 카드 그리드, 1카드 1질문 원칙, `tabular-nums` 숫자 정렬, 미세한 경계선과 얕은 그림자 기반의 표면 계층화 | HeyRadiant / EDL Design System 데이터 밀집 UI 가이드 | 7개 화면 전체의 타이포·간격·카드 반경·그림자 통일(기존 9.7~11.3px와 13~14px 이원화 해소), 모든 금액·건수·날짜에 `tabular-nums` 적용 |
| **상태 배지 & 데이터 테이블** | 고채도 원색 배지 대신 저채도 파스텔 배경 + 고대비 텍스트, `도트 + 텍스트` 패턴, 표 행간 여유 및 열 정렬 일관성 | Enterprise SaaS Design Tokens / WCAG AA 기준 | 모든 상태 배지(`.st`, `.ai-badge`, `.role-badge`)를 시맨틱 파스텔 토큰 + 상태 도트/아이콘 조합으로 통일, 색상 단독 의존 제거 |
| **AI 초안 vs 사람 승인 (HITL)** | *"모델은 초안·제안·준비를 하고, 실행·승인·저장은 사람이 소유한다"*. AI 제안 상태(점선 테두리·신뢰도·출처 링크)와 사람 확정 상태를 시각적으로 명확히 분리. 승인/반려 버튼의 균형된 시각 비중으로 자동화 편향(Automation Bias) 방지 | AI UX Playground / SPR / ReloadUX / Supernova Enterprise HITL 패턴, PRD 100% Draft-First 원칙 | **미검증 AI 초안**: 바이올렛-인디고 계열 점선 테두리(`--ai-border`) + `AI 초안 · 확인 필요` 배지 + 모드(`Mock`/`Live`) + 신뢰도 표기 + 자동 채움 필드 하이라이트(`.is-ai-filled`, 수정 시 해제). **승인 전 가드레일**: 위험도별 좌측 악센트 바·근거 레코드 링크·명시적 사람 결정 안내. **확정 후**: 실선 `사람 확인됨` 상태 전환 |
| **디자인 토큰 & 다크 모드** | Primitive → Semantic → Component 3계층 CSS 변수 구조, `[data-theme="dark"]` 기반 테마 전환, WCAG AA 명도 대비(일반 텍스트 4.5:1, 대형 텍스트/UI 경계 3:1) 준수 | W3C Design Tokens / Ethos Design System / Accessibility.build | `styles.css` `:root`에 전체 토큰 체계 통합, 하드코딩 색상 제거, 라이트/다크 모드 모두 WCAG AA 대비 및 선명한 `:focus-visible` 포커스 링 적용 |

---

## 2. 핵심 디자인 원칙 (RYANLEN ERP Design Constitution)

1. **일관된 밀도와 가독성 (Unified Information Density)**
   - 기존 `styles.css`(11.3px 본문, 9.7px 보조 텍스트)와 `agent.css`(13~14px) 간 스케일 불일치를 해소하고, 한국어 업무 화면에 최적인 **13.5px 기본 본문 / 12px 보조 / 15px 카드 제목 / 22px 페이지 제목 / 26px KPI 수치** 스케일로 통합한다.
   - `Pretendard Variable` 로컬 웹폰트와 `font-variant-numeric: tabular-nums`를 전 화면 수치·표에 강제한다.
2. **AI 제안과 사람 승인의 시각적 경계 (Calibrated AI Trust)**
   - AI가 생성한 초안(OCR 추출값, 연계 프리필, 할 일 추출)과 규칙 기반 이상 점검 경고는 **담당자가 확인·승인하기 전까지 점선 테두리·전용 AI 토큰(`--ai-*`)·신뢰도/모드 칩·필드 강조**로 명확히 구분한다.
   - 승인·반려 결정 화면(`receipt/receipt.html` 상세 모달)에서는 사전 점검 가드레일 카드를 액션 버튼 바로 위에 배치하고, 승인/반려 버튼에 명확한 계층과 안전 여백을 제공한다.
3. **기능 불변·점진적 고도화 (Zero Behavioral Regression)**
   - 기존 DOM ID, `data-*` 속성, `localStorage`/`sync.js` 키, 서버 API 호출 및 RBAC 검증 로직은 단 하나도 변경하지 않는다.
   - 테마 설정(`gw-theme`)은 `ai-groupware-` 접두사를 쓰지 않아 서버 스토어 동기화에 영향을 주지 않는다.
4. **반응형 & 접근성 기본 내장 (Responsive & WCAG AA by Default)**
   - 데스크톱(1440px)과 모바일(390px) 모두 가로 오버플로 없이 카드·필터·KPI·모달이 자연스럽게 재배치되고, 넓은 표는 독립 스크롤 컨테이너(`.data-table-wrap`, `.cost-table-wrap`, `.admin-table-wrap`)로 보호한다.
   - 모든 폼 입력에 명시적 라벨(`label` 또는 `aria-label`), 키보드 포커스 링(`:focus-visible`), 충분한 명도 대비를 보장한다.

---

## 3. 공통 디자인 토큰 체계 (`styles.css`)

### 3.1 색상 토큰 (Light / Dark Semantic Tokens)

| 역할 | 토큰명 | 라이트 모드 | 다크 모드 (`[data-theme="dark"]`) | 용도 |
|---|---|---|---|---|
| 캔버스 배경 | `--background` | `#f5f7fb` | `#0b1120` | 전체 앱 배경 |
| 카드 표면 | `--card` | `#ffffff` | `#111827` | 카드, 모달, 상단바 |
| 보조 표면 | `--muted-bg` | `#f1f4f9` | `#1e293b` | 표 헤더, 검색바, 칩 |
| 호버 표면 | `--hover-bg` | `#f8fafc` | `#1f2937` | 행·버튼 호버 |
| 기본/강조 테두리 | `--border` / `--border-strong` | `#e2e8f0` / `#cbd5e1` | `#1f2b3e` / `#334155` | 카드·입력·구분선 |
| 본문/보조 텍스트 | `--foreground` / `--ink-soft` / `--muted-strong` | `#0f172a` / `#334155` / `#475569` | `#f8fafc` / `#cbd5e1` / `#94a3b8` | WCAG AA ≥ 4.5:1 대비 |
| 브랜드 포인트 | `--primary` / `--primary-hover` | `#4f46e5` / `#4338ca` | `#6366f1` / `#818cf8` | 주요 CTA, 활성 탭 |
| **AI 전용 토큰** | `--ai-bg` / `--ai-border` / `--ai-fg` | `#f5f3ff` / `#a78bfa` / `#5b21b6` | `rgba(139,92,246,0.14)` / `#8b5cf6` / `#ddd6fe` | 미검증 AI 초안·추출 박스 |
| **상태: 성공** | `--success` / `--success-soft` / `--success-ink` | `#15803d` / `#ecfdf5` / `#166534` | `#4ade80` / `rgba(34,197,94,0.16)` / `#86efac` | 승인, 통과, 정상 |
| **상태: 주의** | `--warning` / `--warning-soft` / `--warning-ink` | `#b45309` / `#fffbeb` / `#92400e` | `#fbbf24` / `rgba(245,158,11,0.16)` / `#fde68a` | 미승인, 급증, 증빙 주의 |
| **상태: 위험** | `--danger` / `--danger-soft` / `--danger-ink` | `#dc2626` / `#fef2f2` / `#991b1b` | `#f87171` / `rgba(239,68,68,0.16)` / `#fca5a5` | 중복, 휴폐업, 반려, 삭제 |
| **상태: 정보** | `--info` / `--info-soft` / `--info-ink` | `#2563eb` / `#eff6ff` / `#1e40af` | `#60a5fa` / `rgba(59,130,246,0.16)` / `#bfdbfe` | 모듈 연계, 증빙 첨부 |

### 3.2 타이포그래피 · 간격 · 반경 · 그림자 토큰
- **타이포**: `--text-xs: 11px`, `--text-sm: 12px`, `--text-base: 13.5px`, `--text-md: 15px`, `--text-lg: 18px`, `--text-xl: 22px`, `--text-kpi: 26px`
- **간격 (4px 그리드)**: `--space-1: 4px`, `--space-2: 8px`, `--space-3: 12px`, `--space-4: 16px`, `--space-5: 20px`, `--space-6: 24px`, `--space-7: 28px`, `--space-8: 32px`
- **반경**: `--radius-sm: 6px`, `--radius: 8px`, `--radius-lg: 12px`, `--radius-xl: 16px`, `--radius-full: 999px`
- **그림자**: `--shadow-soft`, `--shadow-card`, `--shadow-lift` (다크 모드에서는 배경 명도 차이와 테두리 대비 중심으로 그림자 강도 조정)

---

## 4. 화면별 개선 요약 (7개 화면)

| 화면 ID | 파일 | 핵심 디자인 개선 사항 |
|---|---|---|
| **SCR-01** | `login.html` | 공통 토큰 기반 인증 카드 재설계, 은은한 배경 그라디언트, 브랜드/서비스 가치 서브카피, 우측 상단 라이트/다크 테마 전환, 접근성 라벨·포커스 링 강화, 가입/초기화 `<dialog>` 통일 |
| **SCR-02** | `index.html` | 4열 KPI 카드 및 시맨틱 델타 칩 정리, 월별 지출 막대/도넛 차트 다크 모드 대응, `주요 이슈 브리핑` 위험도 좌측 악센트 바 & 사전 점검 강조, 업무 요청/채팅의 `AI 할 일 추출` 버튼 통일 및 초안 프리필 시 입력란 AI 하이라이트(`.is-ai-filled`) 적용 |
| **SCR-03** | `sales/sales.html` | 상단 프로젝트 현황 3 KPI + 6단계 상태 카드 토큰 통일, 테이블 상태 도트 배지 및 연계 전표 배지 표시, 상세 모달 내 `연계 매출전표` 상태 강조 및 원클릭 `매출전표 초안 만들기` 액션 정리 |
| **SCR-04** | `cost/cost.html` | `agent.css`의 하드코딩 색상 전면 토큰화, 5열 KPI(런웨이 히어로 카드 강조)와 알림 칩 정비, 지출 입력 모달의 **증빙 첨부 & AI 초안 채우기** 점선 AI 드롭존 + 자동 채움 필드 하이라이트(`.is-ai-filled`) + 승인 전표 연계 배너 고도화 |
| **SCR-05** | `receipt/receipt.html` | 상단 **사전 점검 요약 배너** 위험도별 카운트 칩 정리, 목록 행의 이상 경고/증빙/프로젝트·비용 연계/AI 확인 배지 구분, 등록 모달의 점선 AI OCR 초안 카드 + 필드 하이라이트, 상세 모달의 **승인 전 사전 점검 가드레일 카드**(근거 링크·사람 결정 고지)와 승인/반려 액션 정리 |
| **SCR-06** | `members/members.html` | 인라인 `<style>` 제거 및 공통 스타일 통합, 회원 아바타 이니셜·등급 배지·검색 헤더 건수 요약 추가, 모바일 가로 스크롤 보호 |
| **SCR-07** | `admin/admin.html` | 다이얼로그·섹션 인라인 스타일 전면 제거, 5열 KPI·밑줄 탭 정비, **6번째 탭 `AI 감사·구독`** 고도화(플랜·공급자 모드 배지, 월간 AI 호출량 시각적 프로그레스 게이지 + 80%/100% 임계 색상, 4종 감사 통계 KPI 카드, 감사 로그 상태 배지) |

---

## 5. 로컬 실행 스크린샷 검수 결과 (`docs/design/screenshots/`)

로컬 `server.py`를 기동하고 데스크톱(`1440×900`)과 모바일(`390×844`) 폭에서 7개 화면 및 주요 AI/다크 모드 상태를 캡처해 시각 검수를 완료했다. 검수 과정에서 발견한 모바일 KPI 배지 넘침(`.kpi-row` 줄바꿈)과 회원정보 표 이름 말줄임(`.dir-table` 고정 레이아웃 충돌)을 즉시 수정한 뒤 재캡처로 해결을 확인했다.

- **SCR-01 로그인**: `scr01-login-desktop.png`, `scr01-login-mobile.png`
- **SCR-02 홈 대시보드**: `scr02-home-desktop.png`, `scr02-home-mobile.png`, `scr02-home-dark-desktop.png` (다크 모드)
- **SCR-03 프로젝트 관리**: `scr03-sales-desktop.png`, `scr03-sales-mobile.png`
- **SCR-04 비용관리**: `scr04-cost-desktop.png`, `scr04-cost-mobile.png`
- **SCR-05 전표관리**: `scr05-receipt-desktop.png`, `scr05-receipt-mobile.png`, `scr05-receipt-ocr-modal-desktop.png` (AI OCR 초안·필드 하이라이트), `scr05-receipt-precheck-modal-desktop.png` (승인 전 사전 점검 가드레일)
- **SCR-06 회원정보**: `scr06-members-desktop.png`, `scr06-members-mobile.png`
- **SCR-07 관리자**: `scr07-admin-desktop.png`, `scr07-admin-mobile.png`, `scr07-admin-ai-tab-desktop.png` (AI 감사·구독 탭)

---

## 6. 남은 과제 (후속 디자인·프론트 고도화 후보)

1. **증빙 이미지·PDF 사이드 프리뷰**: 현재 전표/지출 모달의 `첨부 보기`는 새 탭 열기로 동작하며, 향후 모달 내 인라인 썸네일·분할 미리보기 뷰어로 확장할 수 있다.
2. **AI 감사 로그 Diff 상세 뷰어**: `admin/admin.html`의 감사 로그 표에서 각 행 클릭 시 `suggested_json` vs `final_json` 필드 단위 변경 내역을 펼쳐 보는 드로어/모달을 추가할 수 있다.
3. **사이드바 접기(아이콘 레일) 모드**: 데스크톱 1280px 이하 환경에서 넓은 표 공간을 더 확보하기 위한 접이식 아이콘 레일 토글을 선택적으로 확장할 수 있다.

