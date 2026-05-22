import json
import logging
import os

import boto3

from ai.base import BaseAIClient

logger = logging.getLogger(__name__)

PROMPT_TEMPLATE = """당신은 IT 시스템 장애 분석 전문가입니다.
아래 제니퍼 AMP 로그를 분석하여 다음 항목을 JSON 형식으로만 응답해주세요. 다른 텍스트는 포함하지 마세요.

{{"cause": "장애 원인 (간결하게 2~3문장)", "evidence": "원인 추정 근거 (로그에서 발견한 구체적 단서 - 타임스탬프, 에러코드, 스택트레이스 등)", "impact": "영향 범위 (서비스, 트랜잭션, 사용자 영향)", "recommendation": "재발 방지 권고사항 (단계별로)"}}

[로그 내용]
{log_content}"""

# cross-region inference profile ID (Claude Sonnet 4.6)
_MODEL_ID = "us.anthropic.claude-sonnet-4-6"


class BedrockClient(BaseAIClient):
    """AWS Bedrock Converse API를 사용하는 AI 클라이언트"""

    def __init__(self, api_key: str):
        """Bedrock 클라이언트를 초기화한다.

        Args:
            api_key: AWS Access Key ID.
                     Secret Key는 AWS_SECRET_ACCESS_KEY 환경변수에서,
                     Region은 AWS_REGION 환경변수(기본값 ap-northeast-2)에서 읽는다.
        """
        secret = os.getenv("AWS_SECRET_ACCESS_KEY", "")
        token = os.getenv("AWS_SESSION_TOKEN", "")
        region = os.getenv("AWS_REGION", "ap-northeast-2")

        def _mask(v: str) -> str:
            """자격증명 값을 앞 4자만 보이고 나머지를 마스킹한다."""
            return (v[:4] + "****") if len(v) > 4 else ("****" if v else "None")

        logger.debug(
            "[Bedrock] 자격증명 확인\n"
            "  ACCESS_KEY_ID   : %s (길이 %d)\n"
            "  SECRET_ACCESS_KEY: %s (길이 %d)\n"
            "  SESSION_TOKEN   : %s (길이 %d)\n"
            "  REGION          : %s\n"
            "  MODEL_ID        : %s",
            _mask(api_key), len(api_key),
            _mask(secret), len(secret),
            _mask(token), len(token),
            region,
            _MODEL_ID,
        )

        if not api_key:
            raise ValueError("AWS_ACCESS_KEY_ID가 설정되지 않았습니다.")
        if not secret:
            raise ValueError("AWS_SECRET_ACCESS_KEY가 설정되지 않았습니다.")

        self.client = boto3.client(
            "bedrock-runtime",
            aws_access_key_id=api_key,
            aws_secret_access_key=secret,
            aws_session_token=token or None,
            region_name=region,
        )

    def analyze(self, log_content: str) -> dict:
        """Bedrock Converse API로 로그를 분석하고 결과를 반환한다.

        Args:
            log_content: 분석할 로그 텍스트
        Returns:
            분석 결과 딕셔너리 (cause, evidence, impact, recommendation)
        """
        response = self.client.converse(
            modelId=_MODEL_ID,
            messages=[
                {
                    "role": "user",
                    "content": [{"text": PROMPT_TEMPLATE.format(log_content=log_content)}],
                }
            ],
            inferenceConfig={"maxTokens": 1024},
        )
        raw = response["output"]["message"]["content"][0]["text"].strip()
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return {"cause": raw, "evidence": "", "impact": "", "recommendation": ""}
