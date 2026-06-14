# DESIGN.md — incident-autopsy

## 1. 비주얼 테마 및 분위기

**"운영 현장의 분석 도구"** 느낌을 전달하되, 클린하고 신뢰감 있는 라이트 UI를 지향합니다.
랜딩 페이지는 보라/인디고 계열의 글래스모피즘, 앱 페이지는 흰 배경의 미니멀 대시보드 스타일로 분리됩니다.

- **랜딩(landing.html):** `#B4B6CD` 배경 + 반투명 글래스 카드 + mesh gradient 오버레이
- **앱(index.html):** `#F7F7FA` 배경 + 흰색 카드 + 퍼플 계열 강조색
- 불필요한 장식 최소화, 데이터 중심 구성
- 상태 정보(완료/실패/분석 중)가 즉시 눈에 들어오는 레이아웃

---

## 2. 컬러 팔레트

### 앱 페이지 (index.html) — `app.css`

| 역할 | CSS 변수 | 색상 코드 |
|------|---------|----------|
| 전체 배경 | `--bg` | `#F7F7FA` |
| 카드 표면 | `--surface` | `#FFFFFF` |
| 높은 카드 표면 | `--surface-raised` | `#F2F2F6` |
| 입력 배경 | `--input-bg` | `#F0F0F4` |
| 코드·출력 배경 | `--code-bg` | `#0D0D1A` |
| 테두리 | `--border` | `rgba(8,8,20,0.08)` |
| 밝은 테두리 | `--border-bright` | `rgba(8,8,20,0.14)` |
| 주요 텍스트 | `--text` | `#080814` |
| 보조 텍스트 | `--text-muted` | `rgba(8,8,20,0.52)` |
| 미묘한 텍스트 | `--text-subtle` | `rgba(8,8,20,0.30)` |
| 강조색 (퍼플) | `--accent` | `#5B21B6` |
| 강조색 끝 | `--accent-end` | `#7C3AED` |
| 강조 배경 | `--accent-dim` | `rgba(91,33,182,0.08)` |
| 강조 글로우 | `--accent-glow` | `rgba(91,33,182,0.24)` |
| 다크 버튼 | `--dark` | `#09090F` |
| 상태 — 완료 | `--green` / `--green-dim` | `#15803D` / `rgba(21,128,61,0.09)` |
| 상태 — 실패 | `--red` / `--red-dim` | `#B91C1C` / `rgba(185,28,28,0.09)` |
| 상태 — 경고 | `--amber` | `#92400E` |
| 상태 — 높음 | `--orange` / `--orange-dim` | `#C2410C` / `rgba(194,65,12,0.07)` |

### 랜딩 페이지 (landing.html) — `landing.css`

| 역할 | CSS 변수 | 색상 코드 |
|------|---------|----------|
| 전체 배경 | `--bg` | `#B4B6CD` |
| 강조색 | `--accent` | `#4F46E5` |
| 강조색 끝 | `--purple2` | `#7C3AED` |
| 글래스 카드 | `--card` | `rgba(255,255,255,0.60)` |

배경에 mesh gradient 4개가 `background-attachment: fixed`로 고정 적용됨:
- 상단 중앙: `rgba(99,102,241,0.28)`
- 우측 하단: `rgba(139,92,246,0.20)`
- 좌측 중단: `rgba(99,102,241,0.14)`
- 하단 중앙: `rgba(124,58,237,0.12)`

---

## 3. 컴포넌트 스타일

### 네비게이션 (`.site-nav`)
```css
position: fixed; height: 64px; padding: 0 48px;
background: rgba(164,166,192,0.70);          /* 랜딩 */
background: rgba(255,255,255,0.92);           /* 앱 */
backdrop-filter: blur(28px) saturate(180%);
border-bottom: 1px solid rgba(255,255,255,0.22);
```
- 탭 활성: `font-weight: 700; border-bottom: 2px solid var(--accent)`
- 우측 CTA 버튼: `background: #09090F; border-radius: 100px; padding: 9px 20px`

### 카드 (`.card`) — 앱

```css
background: #FFFFFF;
border: 1px solid rgba(8,8,20,0.08);
border-radius: 14px;
padding: 22px;
margin-bottom: 12px;
box-shadow: 0 1px 4px rgba(8,8,20,0.05);
```

### 버튼 — 다크 주요 액션 (`.btn-primary`, `.btn-run`)

```css
background: #09090F;
color: #fff;
border-radius: 8–10px;
padding: 10px 20px;
font-weight: 600;
box-shadow: 0 1px 0 rgba(255,255,255,0.07) inset;
/* 호버 시 퍼플 글로우 */
box-shadow: 0 0 0 3px rgba(91,33,182,0.14), 0 4px 16px rgba(0,0,0,0.20);
/* 비활성 */
opacity: 0.36; cursor: not-allowed;
```

### 버튼 — 보조 (`.btn-secondary`)

```css
background: rgba(255,255,255,0.75);
border: 1px solid rgba(8,8,20,0.14);
border-radius: 8px; padding: 10px 20px;
color: rgba(8,8,20,0.52);
```

### 상태 배지 (`.badge`)

```css
border-radius: 5px; padding: 3px 10px;
font-size: 11px; font-weight: 700;
```

| 클래스 | 배경 | 텍스트 |
|--------|------|--------|
| `.badge-analyzing` | `rgba(91,33,182,0.08)` | `#7C3AED` |
| `.badge-completed` | `rgba(21,128,61,0.09)` | `#15803D` |
| `.badge-failed` | `rgba(185,28,28,0.09)` | `#B91C1C` |
| `.badge-valid` | `rgba(21,128,61,0.09)` | `#15803D` |
| `.badge-invalid` | `rgba(185,28,28,0.09)` | `#B91C1C` |
| `.badge-critical` | `rgba(185,28,28,0.09)` | `#B91C1C` |
| `.badge-high` | `rgba(194,65,12,0.07)` | `#C2410C` |
| `.badge-medium` | `rgba(146,64,14,0.07)` | `#92400E` |
| `.badge-low` | `rgba(21,128,61,0.09)` | `#15803D` |

### 심각도 배지 (`.severity-badge`)

| 클래스 | 배경 | 텍스트 | 특이사항 |
|--------|------|--------|---------|
| `.severity-CRITICAL` | `rgba(185,28,28,0.09)` | `#B91C1C` | pulse 애니메이션 |
| `.severity-HIGH` | `rgba(194,65,12,0.07)` | `#C2410C` | — |
| `.severity-MEDIUM` | `rgba(146,64,14,0.07)` | `#92400E` | — |
| `.severity-LOW` | `rgba(21,128,61,0.09)` | `#15803D` | — |

### 섹션 구분선 (`.section-divider`) — 관리 탭

```css
display: flex; align-items: center; gap: 8px;
font-size: 14px; font-weight: 700;
padding-bottom: 12px; border-bottom: 1px solid var(--border);
margin-bottom: 14px; margin-top: 32px;
/* 좌측 퍼플 바 */
::before { width: 3px; height: 16px; background: var(--accent); border-radius: 2px; }
/* 첫 번째 divider는 margin-top: 0 */
```

### 파일 업로드 영역 (`.upload-area`)

```css
background: #F0F0F4;
border: 1.5px dashed rgba(8,8,20,0.14);
border-radius: 10px; padding: 28px 16px;
/* 드래그·호버 시 */
border-color: #5B21B6; background: rgba(91,33,182,0.08);
/* 파일 선택 완료 시 */
border-color: #15803D; border-style: solid; background: rgba(21,128,61,0.09);
```

### 테이블

```css
/* 헤더 */
background: #F2F2F6; color: rgba(8,8,20,0.30);
font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: .07em;
padding: 10px 16px;
/* 셀 */
padding: 12px 16px; border-bottom: 1px solid rgba(8,8,20,0.08);
/* 행 호버 */
background: rgba(91,33,182,0.03);
/* 행 호버 시 첫 셀 좌측 액센트 바 */
border-left: 2px solid var(--accent);
```

### 로그·보고서 출력 영역 (`.output-area`)

```css
background: #0D0D1A;
border-radius: 10px; padding: 16px;
font-family: 'JetBrains Mono', 'Fira Code', 'Consolas', monospace;
font-size: 12px; color: #C9D1E0;
white-space: pre-wrap; max-height: 320px; overflow-y: auto;
line-height: 1.7;
```

### 입력 필드 / 셀렉트

```css
background: #F0F0F4;
border: 1px solid rgba(8,8,20,0.14);
border-radius: 8px; padding: 10px 14px;
color: #080814;
/* 포커스 시 */
border-color: #5B21B6; outline: none;
```

### 모달

```css
/* 오버레이 */
background: rgba(8,8,20,0.38); backdrop-filter: blur(10px);
/* 모달 본체 */
background: #FFFFFF; border-radius: 20px;
border: 1px solid rgba(8,8,20,0.08);
box-shadow: 0 20px 60px rgba(0,0,0,0.16);
max-width: 700px;
/* 헤더 padding */
padding: 22px 26px 18px;
/* 바디 padding */
padding: 22px 26px;
/* 모달 헤더 — 좌측 액센트 바 */
::before { width: 3px; height: 16px; background: #5B21B6; border-radius: 2px; }
```

### 에러 박스 (`.error-box`)

```css
background: rgba(185,28,28,0.09);
border-left: 3px solid rgba(185,28,28,0.40);
border-radius: 8px; padding: 11px 15px;
color: #B91C1C;
```

### 토스트 (`.toast`)

```css
background: #09090F; color: #fff;
border-radius: 10px; padding: 12px 18px;
box-shadow: 0 8px 28px rgba(0,0,0,0.22);
/* 에러 */
background: #7F1D1D;
/* 정보 */
background: #1e1b4b;
```

### 모니터링 탭 — Grafana 임베드

```css
/* iframe 래퍼 */
border: none; border-radius: 12px; overflow: hidden;
height: 72vh; width: 100%;
```
- `GF_SECURITY_ALLOW_EMBEDDING=true` 설정 필수
- kiosk 모드: URL에 `?kiosk` 파라미터 추가
- 커스텀 테마: `monitoring/grafana/custom.css` 마운트 (Pretendard 폰트, `#F7F7FA` 배경, 퍼플 강조)

---

## 4. 타이포그래피

| 용도 | 폰트 | 굵기 | 크기 |
|------|------|------|------|
| 페이지/탭 제목 | Pretendard | ExtraBold (800) | 20px |
| 카드 제목 | Pretendard | Bold (700) | 14px |
| 본문·레이블 | Pretendard | Regular (400) | 14px |
| 보조 설명 | Pretendard | Regular (400) | 12–13px |
| 섹션 레이블 (uppercase) | Pretendard | Bold (700) | 11px |
| 로그·보고서 출력 | JetBrains Mono | Regular (400) | 12px |
| 상태 배지 텍스트 | Pretendard | Bold (700) | 11px |

**최소 폰트 크기: 11px** (그 이하는 사용하지 않음)

**폰트 로드:**
```html
<!-- Pretendard (메인) -->
<link rel="stylesheet" crossorigin
  href="https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/variable/pretendardvariable-dynamic-subset.css">
```
JetBrains Mono는 시스템 폰트 스택(`'JetBrains Mono', 'Fira Code', 'Consolas', monospace`)으로 폴백.

**letter-spacing 원칙:**
- 제목류: `-0.03em ~ -0.04em` (타이트하게)
- 배지·레이블 상단: `+0.07em ~ +0.09em` (느슨하게, uppercase와 함께)

---

## 5. 레이아웃 원칙

- **간격:** 4px 배수 기준 (4, 6, 8, 12, 16, 20, 22, 24, 28, 32, 48px)
  - 핵심 간격: `8px` (인라인 gap), `12px` (카드 gap), `16px` (패딩 기본), `20px` (카드 내부), `22px` (카드 전체 padding), `24px` (섹션 간)
  - 비표준값 사용 금지: 5px, 7px, 9px, 15px, 18px, 36px
- **최대 너비:** 앱 콘텐츠 `max-width: 960px`, 중앙 정렬
- **상단 여백:** `padding-top: 88px` (fixed nav 64px + 24px 여백)
- **탭 네비게이션:** 상단 고정(64px), 활성 탭은 `border-bottom: 2px solid var(--accent)`
- **페이지 제목 좌측 액센트 바:** `width: 3px; height: 18px; background: var(--accent)`

### 탭 순서 및 레이아웃

| 순서 | 탭 | 레이아웃 |
|------|-----|---------|
| 1 | 로그 분석 | 3열 그리드 step-card (업로드 / AI선택 / 실행) → 결과 블록 수직 배치 |
| 2 | 모니터링 | 대시보드 드롭다운 + Grafana iframe (72vh) |
| 3 | 오류 이력 | 2열 차트 + 전체 너비 테이블, [보기] 클릭 시 모달 |
| 4 | 조치 이력 관리 | 카드 목록 (ChromaDB 우선, 미설치 시 SQLite 폴백) |
| 5 | 관리 | 단일 컬럼, API 키 2열 그리드, Grafana 대시보드 등록 |

### KPI 통계 바 (`.stats-bar`)

```css
display: grid; grid-template-columns: repeat(4, 1fr);
gap: 1px; background: var(--border); /* 구분선 역할 */
border-radius: 14px; overflow: hidden;
/* stat-card */
padding: 20px;
```
- 숫자: `font-size: 24px; font-weight: 800; letter-spacing: -0.04em`
- Critical: `color: #B91C1C` / 성공률: `color: #15803D` / 나머지: `color: #5B21B6`

### 반응형

| 브레이크포인트 | 변경 사항 |
|--------------|---------|
| `≤ 768px` | stats-bar 2열, analyze-steps 1열, charts-row 1열, api-keys-grid 1열 |
| `≤ 480px` | nav padding 축소, nav-cta 숨김, stat-value 20px |

---

## 6. 애니메이션

| 이름 | 용도 |
|------|------|
| `fadeInUp` | 탭 전환 시 페이지 진입 (0.26s) |
| `spin` | 로딩 스피너 (0.7s linear) |
| `pulse` | 일반 펄스 |
| `criticalPulse` | CRITICAL 심각도 배지 글로우 (2.2s) |
| `agentPulse` | 실행 중 에이전트 노드 글로우 (1.4s) |
| `streamCursor` | 스트리밍 커서 깜빡임 (0.8s step-end) |
| `slideDown` | GUID 프리뷰 카드 펼침 (0.25s) |
| `floatA/B/C` | 랜딩 플로팅 요소 상하 움직임 (4.8–7s) |
| `floatMock` | 랜딩 앱 목업 카드 부유 (7s) |

---

## 7. 규칙

- ✅ 상태 배지는 항상 색상 + 텍스트 함께 표시 (색맹 접근성)
- ✅ 분석 중에는 버튼 비활성(`opacity: 0.36`) + 로딩 스피너 표시
- ✅ 보고서·로그 텍스트는 `.output-area`(다크 배경 + 모노 폰트)로 출력
- ✅ API 키 입력 필드는 `type="password"` 처리
- ✅ 제목 좌측에 퍼플 액센트 바(`::before` 3px) 일관 적용
- ✅ CSS 변수(`--accent`, `--orange`, `--red` 등) 사용 — 하드코딩 색상 금지
- ✅ 폰트 크기 최소 11px (그 이하 사용 금지)
- ✅ 간격은 4px 배수 (5px, 7px, 9px, 15px, 18px 등 비표준값 금지)
- ❌ 에러 상황에서 모달 팝업 금지 — `.error-box` 인라인 에러 사용
- ❌ 분석 결과 영역에 일반 배경 사용 금지 — `.output-area`의 다크 코드 배경 유지
