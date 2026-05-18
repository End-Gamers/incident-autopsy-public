# GitHub 이슈 목록

작성일: 2026-05-18

---

## [feat] AWS 인프라 구축

v2 배포를 위한 전체 AWS 리소스 프로비저닝 및 자동화 파이프라인 구성

**Todo**
- [ ] EC2 t4g.small 생성 및 보안그룹 설정 (80, 443, 22)
- [ ] S3 버킷 생성 (incident-autopsy-prod) 및 Intelligent-Tiering 설정
- [ ] Secrets Manager에 API 키 등록 (Bedrock, Slack)
- [ ] CloudWatch 알람 + SNS → EC2 야간 자동 기동 설정
- [ ] EC2 12시간 스케줄링 (Instance Scheduler)
- [ ] GitHub Actions 배포 워크플로우 작성 (SSH + rsync)
- [ ] Nginx 리버스 프록시 + systemd 서비스 등록 (FastAPI, Celery Worker)
- [ ] Redis EC2 내부 설치 및 설정

---

## [feat] v2 백엔드 구현

비동기 AI 분석 파이프라인, Bedrock Claude 연동, WebSocket 실시간 진행상황, v2 API 엔드포인트 통합 완성

**Todo**
- [ ] `create_incident` id 무시 버그 수정 (전달된 id 우선 사용)
- [ ] `AIDispatcher`에 bedrock 제공사 추가
- [ ] EC2 IAM 역할에 Bedrock 권한 부여 및 호출 검증
- [ ] Celery Worker + Redis Pub/Sub 엔드투엔드 테스트
- [ ] WebSocket 진행상황 스트리밍 통합 테스트
- [ ] v2 라우터 전체 (S-01~06) 동작 검증
- [ ] Slack Webhook 알림 3종 (분석시작·완료·RCA승인) 테스트

---

## [feat] v2 프론트엔드 구현

플로우 설계도 6개 화면을 v2 API 기반으로 구현

**Todo**
- [ ] S-01: 로그 업로드 화면 → `POST /api/v2/incidents` 연동
- [ ] S-02: AI 분석 진행 화면 → WebSocket 실시간 진행바 구현
- [ ] S-03: 부검 리포트 화면 (2장) → 인라인 편집 + 저장
- [ ] S-04: RCA 검수·전파 화면 → 최종 승인 버튼
- [ ] S-05: 개선방안 관리 화면 → CRUD
- [ ] S-06: 장애 이력 대시보드 → 검색·필터·통계

---

## [feat] v3 AI 고도화

Groq 전처리 라우팅 도입으로 Bedrock 토큰 절감, RAG 유사사례 검색, Jira 자동 연동

**Todo**
- [ ] `ai/groq_client.py` 구현 및 AIRouter Groq→Bedrock 라우팅 로직 작성
- [ ] `rag/embedder.py` Bedrock Titan Embeddings 구현
- [ ] `rag/chroma_client.py` ChromaDB 저장·검색 구현
- [ ] RCA 승인 시 knowledge-base 자동 저장 연동
- [ ] ChromaDB → S3 주기적 백업 설정
- [ ] `integrations/jira.py` 구현 및 Secrets Manager 연동
- [ ] 개선방안 → Jira 티켓 자동 생성 연동
