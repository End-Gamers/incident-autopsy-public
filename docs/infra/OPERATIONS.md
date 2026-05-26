# 서버 운영 가이드

## 서버 정보

| 항목 | 값 |
|------|-----|
| EC2 인스턴스 | `.env`의 `EC2_INSTANCE_ID` 참조 |
| 리전 | `ap-northeast-2` (서울) |
| 앱 주소 (HTTPS) | `.env`의 `CLOUDFRONT_DOMAIN` 참조 |
| 앱 주소 (직접) | `http://<EC2_HOST>:7777` |
| CloudFront 배포 ID | `.env`의 `CLOUDFRONT_DIST_ID` 참조 |
| SSH 키 | `incident-autopsy-key.pem` (프로젝트 루트, gitignore) |

> ⚠ EC2를 중지 후 재시작하면 퍼블릭 IP가 바뀝니다. `start-server.sh`가 자동으로 `.env`를 업데이트하고 CloudFront 오리진도 갱신합니다.

---

## 자동 스케줄

| 이벤트 | 시간 | 방식 |
|--------|------|------|
| **자동 종료** | 매일 새벽 03:00 KST | EC2 내부 cron |
| **앱 자동 시작** | EC2 부팅 시 | systemd (수동 조치 불필요) |

---

## 서버 시작 (매일 아침)

### 방법 1 — 스크립트 (권장)

```bash
bash infra/start-server.sh
```

자동으로:
1. EC2 인스턴스 시작
2. 퍼블릭 IP 출력
3. `.env`의 `EC2_HOST` 업데이트
4. 앱 실행 상태 확인

### 방법 2 — AWS CLI 직접

```bash
# 1. MFA 토큰 갱신 (만료 시)
aws sts get-session-token \
  --serial-number <MFA_ARN> \
  --token-code <OTP 6자리> \
  --duration-seconds 43200

# 2. .env에 새 자격증명 붙여넣기 후 서버 시작
export $(cat .env | grep -v '^#' | xargs)
aws ec2 start-instances \
  --region ap-northeast-2 \
  --instance-ids $EC2_INSTANCE_ID

# 3. 새 IP 확인
aws ec2 describe-instances \
  --region ap-northeast-2 \
  --instance-ids $EC2_INSTANCE_ID \
  --query "Reservations[0].Instances[0].PublicIpAddress" \
  --output text
```

---

## 서버 수동 종료

```bash
export $(cat .env | grep -v '^#' | xargs)
aws ec2 stop-instances \
  --region ap-northeast-2 \
  --instance-ids $EC2_INSTANCE_ID
```

---

## SSH 접속

```bash
ssh -i incident-autopsy-key.pem ubuntu@<EC2_HOST>
```

---

## 앱 로그 확인 (SSH 접속 후)

```bash
# FastAPI 로그
sudo journalctl -u incident-autopsy -f

# Celery 로그
sudo journalctl -u incident-autopsy-celery -f

# 자동 종료 로그
cat /var/log/auto-shutdown.log
```

## 앱 재시작 (SSH 접속 후)

```bash
sudo systemctl restart incident-autopsy
sudo systemctl restart incident-autopsy-celery
```

---

## MFA 토큰 만료 시 갱신 절차

임시 토큰은 **12시간** 유효합니다. 만료되면 아래 절차로 갱신합니다.

```bash
# 1. 장기 액세스 키로 OTP 인증 (키는 .env에 별도 보관)
AWS_ACCESS_KEY_ID=<AKIA_KEY_ID> \
AWS_SECRET_ACCESS_KEY=<AKIA_SECRET> \
aws sts get-session-token \
  --serial-number <MFA_ARN> \
  --token-code <OTP 6자리> \
  --duration-seconds 43200

# 2. 출력된 값을 .env에 반영
# AWS_ACCESS_KEY_ID=ASIA...
# AWS_SECRET_ACCESS_KEY=...
# AWS_SESSION_TOKEN=...
```

---

## 코드 배포 (수동)

```bash
# SSH 접속 후
cd /opt/incident-autopsy
git pull
source venv/bin/activate
pip install -r requirements.txt
sudo systemctl restart incident-autopsy incident-autopsy-celery
```

---

## 비용 참고

| 항목 | 예상 비용 |
|------|-----------|
| EC2 t4g.small (서울, ~21h/day) | ~$12/월 |
| S3 kbds-s3-endgamers | 사용량 기반 |
| Bedrock Claude Sonnet | 호출 기반 |