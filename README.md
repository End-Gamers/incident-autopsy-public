# incident-autopsy

AI를 활용한 장애 보고서 작성 자동화 프로그램

운영 중 장애 발생 시 **제니퍼 AMP 로그**를 AI로 분석하여 장애 원인 파악, 영향도 분석, 보고서 자동 생성까지 수행하는 자동화 도구입니다.

## 화면 구성

| 탭 순서 | 화면 | 설명 |
|--------|------|------|
| 1 | 로그 분석 | 로그 파일 업로드 후 AI 분석 실행 및 결과 확인 |
| 2 | 오류 이력 | 분석된 장애 보고서 목록 조회 및 상세 확인 |
| 3 | 관리 | AI API 키 등록·관리 및 보고서 타입 등록·삭제 |

## 주요 기능

- 제니퍼 AMP 로그 파일 업로드 및 파싱
- Claude / Grok / Gemini / ChatGPT 중 선택하여 AI 분석
- 장애 원인 및 영향도 자동 분석
- 장애 보고서 자동 생성
- 분석 이력 저장 및 조회
- UI에서 AI API 키 직접 등록·관리

## 기술 스택

| 영역 | 로컬 | AWS |
|------|------|-----|
| Frontend | HTML, JavaScript | S3 + CloudFront |
| Backend | Python (FastAPI) | Lambda / ECS |
| Database | SQLite | DynamoDB (영구 무료) |
| API 키 관리 | SQLite (UI 입력) + `.env` 폴백 | Secrets Manager |

## 시작하기

### 1. 의존성 설치 및 실행

```bash
pip install -r requirements.txt
python app.py
```

브라우저에서 `http://localhost:8000` 접속

### 2. API 키 등록

실행 후 브라우저에서 **설정** 탭으로 이동하여 사용할 AI의 API 키를 입력합니다.
개발 편의를 위해 `.env` 파일로도 초기값을 설정할 수 있습니다. (UI 등록 키가 우선 적용)

```env
# .env (선택 사항)
ANTHROPIC_API_KEY=your_key_here
XAI_API_KEY=your_key_here
GEMINI_API_KEY=your_key_here
OPENAI_API_KEY=your_key_here

DB_TYPE=sqlite   # 로컬: sqlite / AWS: dynamodb
```

## AI 분석 엔진

| AI | 제공사 | API 키 발급 |
|----|--------|------------|
| Claude | Anthropic | console.anthropic.com |
| Grok | xAI | console.x.ai |
| Gemini | Google | aistudio.google.com |
| ChatGPT | OpenAI | platform.openai.com |

## AWS 배포 (예정)

로컬 프로토타입 검증 후 AWS에 배포합니다.
`DB_TYPE=dynamodb`로 변경하면 DynamoDB로 자동 전환되며, API 키 관리는 Secrets Manager로 이전합니다.

## 개발 로드맵

- [ ] 프로젝트 뼈대 구성 (FastAPI + SQLite)
- [ ] 설정 화면 — API 키 등록·관리
- [ ] 로그 분석 화면 — 파일 업로드 및 AI 분석
- [ ] 오류 이력 화면 — 보고서 목록 및 상세 조회
- [ ] 제니퍼 AMP 로그 파싱 모듈
- [ ] AI 분석 엔진 연동 (Claude / Grok / Gemini / ChatGPT)
- [ ] 보고서 생성 모듈
- [ ] 로컬 환경 검증
- [ ] AWS 배포 (DynamoDB + Secrets Manager 전환)

## 기여 방법

커밋 컨벤션, 이슈 연결 방법 등 협업 규칙은 [CONTRIBUTING.md](CONTRIBUTING.md)를 참고하세요.
