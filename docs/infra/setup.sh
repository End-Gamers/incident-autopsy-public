#!/usr/bin/env bash
# AWS CLI로 incident-autopsy v2 최소 인프라를 구성하는 스크립트
# 실행 전: aws configure 또는 환경변수로 자격증명 설정 필요
# 사용법: bash infra/setup.sh [환경이름]  (기본값: prod)

set -euo pipefail

ENV=${1:-prod}
APP_NAME="incident-autopsy"
REGION=${AWS_REGION:-ap-northeast-2}
BUCKET_NAME="${APP_NAME}-${ENV}"
ROLE_NAME="${APP_NAME}-ec2-role-${ENV}"
PROFILE_NAME="${APP_NAME}-ec2-profile-${ENV}"
SG_NAME="${APP_NAME}-sg-${ENV}"
SECRET_NAME="${APP_NAME}/api-keys/${ENV}"

echo "=== incident-autopsy 인프라 구성 시작 ==="
echo "환경: ${ENV} / 리전: ${REGION} / 버킷: ${BUCKET_NAME}"
echo ""

# ──────────────────────────────────────────────
# 1. S3 버킷 생성
# ──────────────────────────────────────────────
echo "[1/5] S3 버킷 생성..."

if aws s3api head-bucket --bucket "${BUCKET_NAME}" --region "${REGION}" 2>/dev/null; then
  echo "  ✓ 버킷 '${BUCKET_NAME}' 이미 존재, 건너뜀"
else
  if [ "${REGION}" = "us-east-1" ]; then
    aws s3api create-bucket \
      --bucket "${BUCKET_NAME}" \
      --region "${REGION}"
  else
    aws s3api create-bucket \
      --bucket "${BUCKET_NAME}" \
      --region "${REGION}" \
      --create-bucket-configuration LocationConstraint="${REGION}"
  fi

  # 퍼블릭 액세스 차단
  aws s3api put-public-access-block \
    --bucket "${BUCKET_NAME}" \
    --public-access-block-configuration \
      "BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true"

  # 버킷 버전 관리 활성화
  aws s3api put-bucket-versioning \
    --bucket "${BUCKET_NAME}" \
    --versioning-configuration Status=Enabled

  echo "  ✓ 버킷 생성 완료: s3://${BUCKET_NAME}"
fi

# S3 디렉토리 구조 초기화 (빈 객체로 폴더 생성)
for PREFIX in "logs/" "analysis/" "reports/"; do
  aws s3api put-object --bucket "${BUCKET_NAME}" --key "${PREFIX}" > /dev/null
done
echo "  ✓ 버킷 구조 초기화: logs/ analysis/ reports/"

# ──────────────────────────────────────────────
# 2. IAM 역할 + 인스턴스 프로파일 생성
# ──────────────────────────────────────────────
echo ""
echo "[2/5] IAM 역할 생성..."

TRUST_POLICY='{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Principal": { "Service": "ec2.amazonaws.com" },
    "Action": "sts:AssumeRole"
  }]
}'

if aws iam get-role --role-name "${ROLE_NAME}" 2>/dev/null; then
  echo "  ✓ IAM 역할 '${ROLE_NAME}' 이미 존재, 건너뜀"
else
  aws iam create-role \
    --role-name "${ROLE_NAME}" \
    --assume-role-policy-document "${TRUST_POLICY}" \
    --description "incident-autopsy EC2 인스턴스 역할 (S3, Bedrock, Secrets Manager, CloudWatch)" \
    > /dev/null
  echo "  ✓ IAM 역할 생성: ${ROLE_NAME}"
fi

# 인라인 정책 부여 (S3, Bedrock, Secrets Manager, CloudWatch Logs)
aws iam put-role-policy \
  --role-name "${ROLE_NAME}" \
  --policy-name "${APP_NAME}-policy-${ENV}" \
  --policy-document "{
    \"Version\": \"2012-10-17\",
    \"Statement\": [
      {
        \"Sid\": \"S3Access\",
        \"Effect\": \"Allow\",
        \"Action\": [\"s3:GetObject\",\"s3:PutObject\",\"s3:DeleteObject\",\"s3:ListBucket\"],
        \"Resource\": [
          \"arn:aws:s3:::${BUCKET_NAME}\",
          \"arn:aws:s3:::${BUCKET_NAME}/*\"
        ]
      },
      {
        \"Sid\": \"BedrockAccess\",
        \"Effect\": \"Allow\",
        \"Action\": [\"bedrock:InvokeModel\",\"bedrock:InvokeModelWithResponseStream\"],
        \"Resource\": \"arn:aws:bedrock:*::foundation-model/anthropic.*\"
      },
      {
        \"Sid\": \"SecretsManagerAccess\",
        \"Effect\": \"Allow\",
        \"Action\": [\"secretsmanager:GetSecretValue\",\"secretsmanager:DescribeSecret\"],
        \"Resource\": \"arn:aws:secretsmanager:${REGION}:*:secret:${APP_NAME}/*\"
      },
      {
        \"Sid\": \"CloudWatchLogs\",
        \"Effect\": \"Allow\",
        \"Action\": [
          \"logs:CreateLogGroup\",\"logs:CreateLogStream\",
          \"logs:PutLogEvents\",\"logs:DescribeLogStreams\"
        ],
        \"Resource\": \"arn:aws:logs:${REGION}:*:log-group:/aws/ec2/${APP_NAME}*\"
      }
    ]
  }"
echo "  ✓ IAM 정책 연결 완료"

# 인스턴스 프로파일 생성 및 역할 연결
if ! aws iam get-instance-profile --instance-profile-name "${PROFILE_NAME}" 2>/dev/null; then
  aws iam create-instance-profile --instance-profile-name "${PROFILE_NAME}" > /dev/null
  aws iam add-role-to-instance-profile \
    --instance-profile-name "${PROFILE_NAME}" \
    --role-name "${ROLE_NAME}"
  echo "  ✓ 인스턴스 프로파일 생성: ${PROFILE_NAME}"
else
  echo "  ✓ 인스턴스 프로파일 '${PROFILE_NAME}' 이미 존재, 건너뜀"
fi

# ──────────────────────────────────────────────
# 3. 보안 그룹 생성
# ──────────────────────────────────────────────
echo ""
echo "[3/5] 보안 그룹 생성..."

# 기본 VPC ID 조회
VPC_ID=$(aws ec2 describe-vpcs \
  --region "${REGION}" \
  --filters "Name=isDefault,Values=true" \
  --query "Vpcs[0].VpcId" \
  --output text)
echo "  기본 VPC: ${VPC_ID}"

# 보안 그룹 중복 확인
SG_ID=$(aws ec2 describe-security-groups \
  --region "${REGION}" \
  --filters "Name=group-name,Values=${SG_NAME}" "Name=vpc-id,Values=${VPC_ID}" \
  --query "SecurityGroups[0].GroupId" \
  --output text 2>/dev/null || echo "None")

if [ "${SG_ID}" = "None" ] || [ -z "${SG_ID}" ]; then
  SG_ID=$(aws ec2 create-security-group \
    --region "${REGION}" \
    --group-name "${SG_NAME}" \
    --description "incident-autopsy EC2 보안 그룹" \
    --vpc-id "${VPC_ID}" \
    --query "GroupId" \
    --output text)

  # SSH (22) - 필요 시 특정 IP로 제한 권장
  aws ec2 authorize-security-group-ingress \
    --region "${REGION}" \
    --group-id "${SG_ID}" \
    --protocol tcp --port 22 --cidr "0.0.0.0/0"

  # HTTP (80)
  aws ec2 authorize-security-group-ingress \
    --region "${REGION}" \
    --group-id "${SG_ID}" \
    --protocol tcp --port 80 --cidr "0.0.0.0/0"

  # HTTPS (443)
  aws ec2 authorize-security-group-ingress \
    --region "${REGION}" \
    --group-id "${SG_ID}" \
    --protocol tcp --port 443 --cidr "0.0.0.0/0"

  echo "  ✓ 보안 그룹 생성: ${SG_ID} (포트 22, 80, 443)"
else
  echo "  ✓ 보안 그룹 '${SG_NAME}' 이미 존재: ${SG_ID}"
fi

# ──────────────────────────────────────────────
# 4. Secrets Manager 시크릿 생성
# ──────────────────────────────────────────────
echo ""
echo "[4/5] Secrets Manager 시크릿 생성..."

SECRET_VALUE='{
  "ANTHROPIC_API_KEY": "",
  "XAI_API_KEY": "",
  "GEMINI_API_KEY": "",
  "OPENAI_API_KEY": "",
  "SLACK_WEBHOOK_URL": ""
}'

if aws secretsmanager describe-secret --secret-id "${SECRET_NAME}" --region "${REGION}" 2>/dev/null; then
  echo "  ✓ 시크릿 '${SECRET_NAME}' 이미 존재, 건너뜀"
else
  aws secretsmanager create-secret \
    --region "${REGION}" \
    --name "${SECRET_NAME}" \
    --description "incident-autopsy AI API 키 모음" \
    --secret-string "${SECRET_VALUE}" \
    > /dev/null
  echo "  ✓ 시크릿 생성: ${SECRET_NAME}"
  echo "  ⚠ AWS 콘솔 또는 CLI에서 실제 API 키 값을 업데이트하세요:"
  echo "    aws secretsmanager update-secret --secret-id ${SECRET_NAME} --secret-string '{...}'"
fi

# ──────────────────────────────────────────────
# 5. CloudWatch 로그 그룹 생성
# ──────────────────────────────────────────────
echo ""
echo "[5/5] CloudWatch 로그 그룹 생성..."

LOG_GROUP="/aws/ec2/${APP_NAME}-${ENV}"

if aws logs describe-log-groups \
  --region "${REGION}" \
  --log-group-name-prefix "${LOG_GROUP}" \
  --query "logGroups[?logGroupName=='${LOG_GROUP}']" \
  --output text | grep -q "${LOG_GROUP}" 2>/dev/null; then
  echo "  ✓ 로그 그룹 '${LOG_GROUP}' 이미 존재, 건너뜀"
else
  aws logs create-log-group \
    --region "${REGION}" \
    --log-group-name "${LOG_GROUP}"

  # 30일 보존 정책
  aws logs put-retention-policy \
    --region "${REGION}" \
    --log-group-name "${LOG_GROUP}" \
    --retention-in-days 30

  echo "  ✓ 로그 그룹 생성: ${LOG_GROUP} (보존 30일)"
fi

# ──────────────────────────────────────────────
# 완료 요약
# ──────────────────────────────────────────────
echo ""
echo "=== 인프라 구성 완료 ==="
echo ""
echo "  S3 버킷:           s3://${BUCKET_NAME}"
echo "  IAM 역할:          ${ROLE_NAME}"
echo "  인스턴스 프로파일:  ${PROFILE_NAME}"
echo "  보안 그룹:         ${SG_ID} (${SG_NAME})"
echo "  Secrets Manager:  ${SECRET_NAME}"
echo "  CloudWatch 로그:   ${LOG_GROUP}"
echo ""
echo "다음 단계:"
echo "  1. API 키를 Secrets Manager에 업데이트"
echo "  2. bash infra/launch-ec2.sh 로 EC2 인스턴스 생성"
echo "  3. EC2에 앱 배포 후 Nginx + Certbot으로 HTTPS 설정"
