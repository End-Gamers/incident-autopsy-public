#!/usr/bin/env bash
# EC2 인스턴스를 시작하고 접속 가능 상태가 될 때까지 대기하는 스크립트
# 사용법: bash infra/start-server.sh

set -euo pipefail

REGION="ap-northeast-2"
KEY_PATH="$(dirname "$0")/../incident-autopsy-key.pem"

# .env에서 자격증명 및 인스턴스 정보 로드
if [ -f "$(dirname "$0")/../.env" ]; then
  export $(cat "$(dirname "$0")/../.env" | grep -v '^#' | grep -v '^$' | xargs)
fi

INSTANCE_ID="${EC2_INSTANCE_ID:?'.env에 EC2_INSTANCE_ID가 없습니다'}"

echo "=== incident-autopsy 서버 시작 ==="

# 현재 상태 확인
STATE=$(aws ec2 describe-instances \
  --region $REGION \
  --instance-ids $INSTANCE_ID \
  --query "Reservations[0].Instances[0].State.Name" \
  --output text)

echo "현재 상태: $STATE"

if [ "$STATE" = "running" ]; then
  echo "이미 실행 중입니다."
else
  # 인스턴스 시작
  aws ec2 start-instances --region $REGION --instance-ids $INSTANCE_ID > /dev/null
  echo "시작 요청 완료. 대기 중..."
  aws ec2 wait instance-running --region $REGION --instance-ids $INSTANCE_ID
  echo "✓ 인스턴스 실행됨"
fi

# 퍼블릭 IP 조회 (재시작 시 IP가 바뀔 수 있음)
PUBLIC_IP=$(aws ec2 describe-instances \
  --region $REGION \
  --instance-ids $INSTANCE_ID \
  --query "Reservations[0].Instances[0].PublicIpAddress" \
  --output text)

echo ""
echo "  퍼블릭 IP : $PUBLIC_IP"
echo "  앱 주소   : http://$PUBLIC_IP:7777"
echo "  SSH 접속  : ssh -i $KEY_PATH ubuntu@$PUBLIC_IP"
echo ""

# IP가 바뀌었으면 .env 및 CloudFront 오리진 업데이트
ENV_FILE="$(dirname "$0")/../.env"
CURRENT_IP=$(grep "^EC2_HOST=" $ENV_FILE | cut -d= -f2)
if [ "$CURRENT_IP" != "$PUBLIC_IP" ]; then
  sed -i "s/^EC2_HOST=.*/EC2_HOST=$PUBLIC_IP/" $ENV_FILE
  echo "✓ .env EC2_HOST 업데이트: $CURRENT_IP → $PUBLIC_IP"

  # CloudFront 오리진 도메인 업데이트
  DIST_ID=$(grep "^CLOUDFRONT_DIST_ID=" $ENV_FILE | cut -d= -f2)
  NEW_DNS="ec2-$(echo $PUBLIC_IP | tr '.' '-').ap-northeast-2.compute.amazonaws.com"
  if [ -n "$DIST_ID" ]; then
    ETAG=$(aws cloudfront get-distribution-config --id $DIST_ID --query "ETag" --output text)
    aws cloudfront get-distribution-config --id $DIST_ID \
      --query "DistributionConfig" --output json \
      | python3 -c "
import sys, json
cfg = json.load(sys.stdin)
cfg['Origins']['Items'][0]['DomainName'] = '$NEW_DNS'
print(json.dumps(cfg))
" > /tmp/cf-update.json
    aws cloudfront update-distribution \
      --id $DIST_ID \
      --if-match $ETAG \
      --distribution-config file:///tmp/cf-update.json > /dev/null
    rm /tmp/cf-update.json
    echo "✓ CloudFront 오리진 업데이트: $NEW_DNS"
  fi
fi

# SSH 연결 대기 (앱 자동 시작 확인)
echo "SSH 연결 대기 중..."
for i in $(seq 1 12); do
  if ssh -i "$KEY_PATH" -o StrictHostKeyChecking=no -o ConnectTimeout=5 \
    ubuntu@$PUBLIC_IP "systemctl is-active incident-autopsy" 2>/dev/null | grep -q "active"; then
    echo "✓ 앱 정상 실행 중"
    break
  fi
  echo "  대기 중... ($i/12)"
  sleep 5
done

echo ""
echo "=== 완료 ==="