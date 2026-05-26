#!/usr/bin/env bash
# EC2 t4g.small 인스턴스를 생성하고 앱 실행 환경을 초기화하는 스크립트
# 선행 조건: bash infra/setup.sh 실행 완료
# 사용법: bash infra/launch-ec2.sh [환경이름]  (기본값: prod)

set -euo pipefail

ENV=${1:-prod}
APP_NAME="incident-autopsy"
REGION=${AWS_REGION:-ap-northeast-2}
INSTANCE_TYPE="t4g.small"
KEY_NAME="${APP_NAME}-key-${ENV}"
SG_NAME="${APP_NAME}-sg-${ENV}"
PROFILE_NAME="${APP_NAME}-ec2-profile-${ENV}"
BUCKET_NAME="${APP_NAME}-${ENV}"

echo "=== EC2 인스턴스 생성 시작 ==="
echo "타입: ${INSTANCE_TYPE} / 리전: ${REGION}"
echo ""

# ──────────────────────────────────────────────
# 1. AMI 조회 (Ubuntu 22.04 ARM64 최신 버전)
# ──────────────────────────────────────────────
echo "[1/4] ARM64 Ubuntu 22.04 AMI 조회..."
AMI_ID=$(aws ec2 describe-images \
  --region "${REGION}" \
  --owners amazon \
  --filters \
    "Name=name,Values=ubuntu/images/hvm-ssd/ubuntu-jammy-22.04-arm64-server-*" \
    "Name=state,Values=available" \
  --query "sort_by(Images, &CreationDate)[-1].ImageId" \
  --output text)
echo "  ✓ AMI: ${AMI_ID}"

# ──────────────────────────────────────────────
# 2. SSH 키 페어 생성
# ──────────────────────────────────────────────
echo ""
echo "[2/4] SSH 키 페어 확인..."

if aws ec2 describe-key-pairs --key-names "${KEY_NAME}" --region "${REGION}" 2>/dev/null; then
  echo "  ✓ 키 페어 '${KEY_NAME}' 이미 존재, 건너뜀"
else
  aws ec2 create-key-pair \
    --key-name "${KEY_NAME}" \
    --region "${REGION}" \
    --query "KeyMaterial" \
    --output text > "${KEY_NAME}.pem"
  chmod 400 "${KEY_NAME}.pem"
  echo "  ✓ 키 페어 생성: ${KEY_NAME}.pem (현재 디렉토리에 저장)"
  echo "  ⚠ 키 파일을 안전한 곳에 보관하고 절대 커밋하지 마세요!"
fi

# ──────────────────────────────────────────────
# 3. 보안 그룹 ID 조회
# ──────────────────────────────────────────────
VPC_ID=$(aws ec2 describe-vpcs \
  --region "${REGION}" \
  --filters "Name=isDefault,Values=true" \
  --query "Vpcs[0].VpcId" \
  --output text)

SG_ID=$(aws ec2 describe-security-groups \
  --region "${REGION}" \
  --filters "Name=group-name,Values=${SG_NAME}" "Name=vpc-id,Values=${VPC_ID}" \
  --query "SecurityGroups[0].GroupId" \
  --output text)

# ──────────────────────────────────────────────
# 4. EC2 인스턴스 생성 (User Data로 앱 환경 초기화)
# ──────────────────────────────────────────────
echo ""
echo "[3/4] EC2 인스턴스 생성..."

USER_DATA=$(cat <<'USERDATA'
#!/bin/bash
set -e

# 패키지 업데이트 및 기본 도구 설치
apt-get update -y
apt-get install -y python3 python3-pip python3-venv git nginx redis-server awscli

# 앱 디렉토리 생성
mkdir -p /opt/incident-autopsy
cd /opt/incident-autopsy

# Python 가상환경 구성
python3 -m venv venv
source venv/bin/activate

# Nginx 기본 설정 (HTTP → FastAPI 프록시)
cat > /etc/nginx/sites-available/incident-autopsy <<'NGINX'
server {
    listen 80;
    server_name _;

    client_max_body_size 15M;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    }

    location /ws/ {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
    }
}
NGINX

ln -sf /etc/nginx/sites-available/incident-autopsy /etc/nginx/sites-enabled/
rm -f /etc/nginx/sites-enabled/default
systemctl enable nginx
systemctl start nginx

# Redis 활성화
systemctl enable redis-server
systemctl start redis-server

echo "User Data 초기화 완료" >> /var/log/incident-autopsy-init.log
USERDATA
)

INSTANCE_ID=$(aws ec2 run-instances \
  --region "${REGION}" \
  --image-id "${AMI_ID}" \
  --instance-type "${INSTANCE_TYPE}" \
  --key-name "${KEY_NAME}" \
  --security-group-ids "${SG_ID}" \
  --iam-instance-profile Name="${PROFILE_NAME}" \
  --user-data "${USER_DATA}" \
  --tag-specifications \
    "ResourceType=instance,Tags=[{Key=Name,Value=${APP_NAME}-${ENV}},{Key=Env,Value=${ENV}}]" \
  --query "Instances[0].InstanceId" \
  --output text)

echo "  ✓ 인스턴스 생성: ${INSTANCE_ID}"
echo "  인스턴스 시작 대기 중..."

aws ec2 wait instance-running --instance-ids "${INSTANCE_ID}" --region "${REGION}"

PUBLIC_IP=$(aws ec2 describe-instances \
  --region "${REGION}" \
  --instance-ids "${INSTANCE_ID}" \
  --query "Reservations[0].Instances[0].PublicIpAddress" \
  --output text)

# ──────────────────────────────────────────────
# 완료 요약
# ──────────────────────────────────────────────
echo ""
echo "[4/4] 완료"
echo ""
echo "=== EC2 인스턴스 생성 완료 ==="
echo ""
echo "  인스턴스 ID:  ${INSTANCE_ID}"
echo "  퍼블릭 IP:    ${PUBLIC_IP}"
echo "  접속 명령:    ssh -i ${KEY_NAME}.pem ubuntu@${PUBLIC_IP}"
echo ""
echo "다음 단계 (서버 접속 후):"
echo "  1. git clone https://github.com/<your-org>/incident-autopsy /opt/incident-autopsy"
echo "  2. cd /opt/incident-autopsy && source venv/bin/activate"
echo "  3. pip install -r requirements.txt"
echo "  4. AWS_REGION=${REGION} BUCKET_NAME=${BUCKET_NAME} uvicorn app:app --host 0.0.0.0 --port 8000"
echo "  5. celery -A tasks.celery_app worker --loglevel=info &"
