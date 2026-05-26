# DESIGN.md — incident-autopsy

## 1. 비주얼 테마 및 분위기

**"운영 현장의 분석 도구"** 느낌을 전달해야 합니다.
장애 상황처럼 긴장감이 높은 환경에서 사용되므로 정보가 명확하게 보이고 빠르게 판단할 수 있는 인터페이스를 지향합니다.
소셜 앱이나 마케팅 페이지처럼 화려하지 않으며, IT 운영자가 신뢰할 수 있는 **기술적 분석 대시보드** 분위기입니다.

- 다크 모드 기반 (야간 장애 대응 시 눈 피로 감소)
- 상태 정보(완료/실패/분석 중)가 즉시 눈에 들어오는 레이아웃
- 불필요한 장식 최소화, 데이터 중심 구성

---

## 2. 컬러 팔레트

| 역할 | 색상 코드 | 용도 |
|------|----------|------|
| 기본 배경 | `#0F1117` | 전체 페이지 배경 |
| 카드 표면 | `#1C1F26` | 콘텐츠 카드, 모달 |
| 테두리 | `#2E3138` | 카드 테두리, 구분선 |
| 주요 강조색 | `#4F8EF7` | 버튼, 탭 활성 강조선, 링크 |
| 상태 — 분석 중 | `#3B82F6` (텍스트) / `#1D3461` (배경) | 분석 중 배지 |
| 상태 — 완료 | `#22C55E` (텍스트) / `#14301F` (배경) | 완료 배지 |
| 상태 — 실패 | `#EF4444` (텍스트) / `#2D1B1B` (배경) | 실패 배지, 에러 박스 |
| 주요 텍스트 | `#F0F2F5` | 제목, 본문 |
| 보조 텍스트 | `#8B8FA8` | 레이블, 부연 설명 |
| 출력 영역 배경 | `#141720` | 로그·보고서 출력, 테이블 헤더, 입력 필드 |

---

## 3. 컴포넌트 스타일

### 카드
```css
border-radius: 12px;
background: #1C1F26;
padding: 20px;
border: 1px solid #2E3138;
```

### 버튼 — 주요 액션 (분석 시작, 저장)
```css
background: #4F8EF7;
color: #FFFFFF;
border-radius: 8px;
padding: 10px 24px;
font-weight: 600;
/* 비활성 시 */
opacity: 0.4;
cursor: not-allowed;
```

### 버튼 — 보조 액션 (새 분석 시작, 닫기)
```css
background: transparent;
color: #8B8FA8;
border: 1px solid #2E3138;
border-radius: 8px;
padding: 10px 24px;
```

### 상태 배지
```css
border-radius: 6px;
padding: 3px 10px;
font-size: 12px;
font-weight: 600;

/* 분석 중 */
background: #1D3461; color: #3B82F6;
/* 완료 */
background: #14301F; color: #22C55E;
/* 실패 */
background: #2D1B1B; color: #EF4444;
```

### 파일 업로드 영역
```css
border: 2px dashed #2E3138;
border-radius: 12px;
background: #141720;
padding: 40px;
text-align: center;
/* 드래그 오버 시 */
border-color: #4F8EF7;
background: #1A2035;
```

### 테이블
```css
/* 헤더 */
background: #141720; color: #8B8FA8; font-size: 12px; text-transform: uppercase;
/* 행 구분 */
border-bottom: 1px solid #2E3138;
/* 호버 */
background: #21242D;
```

### 로그·보고서 출력 영역
```css
background: #141720;
border-radius: 8px;
padding: 16px;
font-family: 'JetBrains Mono', 'Fira Code', monospace;
font-size: 13px;
color: #C9D1E0;
white-space: pre-wrap;
max-height: 320px;
overflow-y: auto;
```

### 입력 필드 (API 키)
```css
background: #141720;
border: 1px solid #2E3138;
border-radius: 8px;
padding: 10px 14px;
color: #F0F2F5;
/* 포커스 시 */
border-color: #4F8EF7;
outline: none;
```

### 경고·에러 박스
```css
background: #2D1B1B;
border-left: 4px solid #EF4444;
border-radius: 8px;
padding: 14px 16px;
color: #EF4444;
```

### 모달
```css
background: #1C1F26;
border-radius: 16px;
border: 1px solid #2E3138;
max-width: 680px;
/* 오버레이 */
background: rgba(0, 0, 0, 0.7);
```

### 접기/펼치기 섹션 (Collapsible)
```css
/* 컨테이너 */
border: 1px solid #2E3138;
border-radius: 8px;
overflow: hidden;
margin-bottom: 12px;

/* 토글 버튼 */
width: 100%;
background: #1C1F2E;
color: #C4C7D9;
font-size: 14px;
font-weight: 600;
padding: 12px 16px;
text-align: left;
cursor: pointer;
/* 호버·열림 시 */
background: #22263A;

/* 본문 */
padding: 14px 16px;
background: #141720;
```

### 완료 보고서 카드
```css
/* 카드 컨테이너 */
border: 1px solid #2E3138;
border-radius: 8px;
margin-bottom: 10px;

/* 카드 헤더 (클릭 가능) */
display: flex;
align-items: center;
padding: 10px 14px;
background: #1C1F2E;
cursor: pointer;
/* 호버 시 */
background: #22263A;

/* 카드 본문 */
padding: 14px 16px;
background: #141720;
```

### 다운로드 링크 (완료 보고서 파일명)
```css
color: #22C55E;      /* 성공/완료 계열 초록색 */
text-decoration: none;
/* 타입 불일치 시 */
color: #F56565 !important;
```

### 타입 불일치 배지
```css
background: #2D1B1B;
border: 1px solid #F56565;
color: #F56565;
font-size: 11px;
padding: 2px 8px;
border-radius: 4px;
```

### 분석 레이블 / 값
```css
/* 레이블 */
font-size: 11px;
color: #8B8FA8;
font-weight: 600;
text-transform: uppercase;
letter-spacing: 0.05em;
margin-bottom: 4px;

/* 값 */
font-size: 13px;
color: #C4C7D9;
line-height: 1.6;
white-space: pre-wrap;
```

### 태그 칩 (핵심 요구사항 목록)
```css
display: inline-block;
background: #22263A;
border: 1px solid #2E3138;
color: #8B8FA8;
font-size: 11px;
padding: 2px 8px;
border-radius: 12px;
margin: 2px;
```

### 심각도 배지 (Severity)
```css
/* Critical */
background: #2D1B1B; color: #EF4444;
/* High */
background: #2D1F0F; color: #F97316;
/* Medium */
background: #27230D; color: #EAB308;
/* Low */
background: #14301F; color: #22C55E;
```
CSS 클래스명: `badge-critical`, `badge-high`, `badge-medium`, `badge-low`

### 분석 결과 그리드 (로그 분석 결과 화면)
```css
/* 그리드 컨테이너 */
background: #141720;
border-radius: 8px;
padding: 16px;

/* 행 */
display: flex; gap: 0;
padding: 10px 0;
border-bottom: 1px solid #2E3138;

/* 레이블 열 */
font-size: 12px; color: #8B8FA8; font-weight: 600;
text-transform: uppercase; letter-spacing: .05em;
min-width: 120px;

/* 값 열 */
font-size: 13px; color: #C4C7D9;
line-height: 1.6; white-space: pre-wrap;
```

### 즉시 조치 목록 (action-list)
```css
list-style: none;
li::before { content: attr(data-num); background: #22263A; border-radius: 4px; padding: 1px 6px; color: #8B8FA8; }
```

### 보고서 항목 채우기 테이블 (report-fields-table)
```css
/* 헤더 */
background: #141720; color: #8B8FA8; font-size: 11px;
/* 빈 항목 */
color: #4A4D5E; font-style: italic;
```

---

## 4. 타이포그래피

| 용도 | 폰트 | 굵기 | 크기 |
|------|------|------|------|
| 페이지/탭 제목 | Inter | Semi Bold (600) | 20px |
| 카드 제목 | Inter | Semi Bold (600) | 16px |
| 본문·레이블 | Inter | Regular (400) | 14px |
| 보조 설명 | Inter | Regular (400) | 12px |
| 로그·보고서 출력 | JetBrains Mono | Regular (400) | 13px |
| 상태 배지 텍스트 | Inter | Semi Bold (600) | 12px |

### 폰트 로드 (Google Fonts CDN)
```html
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;600&family=JetBrains+Mono&display=swap" rel="stylesheet">
```

---

## 5. 레이아웃 원칙

- **간격:** 8px 배수 (8, 16, 24, 32, 48px)
- **최대 너비:** 콘텐츠 영역 `max-width: 960px`, 중앙 정렬
- **탭 네비게이션:** 상단 고정, 활성 탭은 하단 `2px solid #4F8EF7` 강조선
- **반응형:** 노트북/데스크탑 기준 (모바일 대응은 2차 목표)

### 탭별 레이아웃 방향

| 탭 | 레이아웃 |
|----|---------|
| 로그 분석 | 단일 컬럼, 업로드 → AI 선택 → 결과 순 수직 배치 |
| 오류 이력 | 전체 너비 테이블, [보기] 클릭 시 모달 |
| 설정 | 단일 컬럼, AI별 입력 그룹 카드 |

---

## 6. 권장 사항 및 금지 사항

- ✅ 상태 배지는 항상 색상 + 텍스트 함께 표시 (색맹 접근성)
- ✅ 분석 중에는 버튼 비활성 + 로딩 스피너 표시
- ✅ 보고서·로그 텍스트는 고정폭 폰트(JetBrains Mono)로 출력
- ✅ API 키 입력 필드는 기본 `type="password"` 처리
- ❌ 흰색 배경 사용 금지 (장시간 사용 시 눈 피로)
- ❌ 에러 상황에서 모달 팝업 금지 — 인라인 에러 메시지 사용 (흐름 방해 방지)
- ❌ 분석 결과 영역에 일반 본문 폰트 사용 금지 (가독성 저하)
