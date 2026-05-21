import json
import os

import botocore.auth
import botocore.awsrequest
import botocore.credentials
import httpx

from ai.base import BaseAIClient

MODEL_ID = "anthropic.claude-haiku-4-5-20251001-v1:0"

PROMPT_TEMPLATE = """당신은 IT 시스템 장애 분석 전문가입니다.
아래 제니퍼 AMP 로그를 분석하여 다음 항목을 JSON 형식으로만 응답해주세요. 다른 텍스트는 포함하지 마세요.

{{"cause": "장애 원인 (간결하게 2~3문장)", "evidence": "원인 추정 근거 (로그에서 발견한 구체적 단서 - 타임스탬프, 에러코드, 스택트레이스 등)", "impact": "영향 범위 (서비스, 트랜잭션, 사용자 영향)", "recommendation": "재발 방지 권고사항 (단계별로)"}}

[로그 내용]
{log_content}"""


class BedrockClient(BaseAIClient):
    """AWS Bedrock Claude 모델에 SigV4 직접 서명으로 요청하는 AI 클라이언트"""

    def __init__(self, _api_key: str):
        """Bedrock 클라이언트를 초기화한다.
        boto3의 URL 이중 인코딩 버그를 우회하기 위해 botocore + httpx로 직접 요청한다.
        AWS 자격증명은 환경변수(AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, AWS_SESSION_TOKEN)에서 읽는다.

        Args:
            _api_key: 미사용. Bedrock은 AWS 자격증명으로 인증하므로 무시된다.
        """
        self.region = os.getenv("AWS_REGION", "ap-northeast-2")
        self.creds = botocore.credentials.Credentials(
            access_key=os.getenv("AWS_ACCESS_KEY_ID"),
            secret_key=os.getenv("AWS_SECRET_ACCESS_KEY"),
            token=os.getenv("AWS_SESSION_TOKEN") or None,
        )

    def analyze(self, log_content: str) -> dict:
        """Bedrock Claude API로 로그를 분석하고 결과를 반환한다.
        URL 경로에 모델 ID를 리터럴(':' 미인코딩)로 전달하여 SigV4 서명 불일치를 방지한다.

        Args:
            log_content: 분석할 로그 텍스트
        Returns:
            분석 결과 딕셔너리 (cause, evidence, impact, recommendation)
        """
        url = f"https://bedrock-runtime.{self.region}.amazonaws.com/model/{MODEL_ID}/invoke"
        payload = json.dumps({
            "anthropic_version": "bedrock-2023-05-31",
            "max_tokens": 1024,
            "messages": [{"role": "user", "content": PROMPT_TEMPLATE.format(log_content=log_content)}],
        }).encode()

        # botocore로 SigV4 서명 생성 (URL의 ':' 를 인코딩 없이 그대로 사용)
        aws_req = botocore.awsrequest.AWSRequest(
            method="POST",
            url=url,
            data=payload,
            headers={"Content-Type": "application/json"},
        )
        botocore.auth.SigV4Auth(self.creds, "bedrock", self.region).add_auth(aws_req)

        with httpx.Client() as http:
            resp = http.post(url, content=payload, headers=dict(aws_req.headers))
            resp.raise_for_status()

        raw = resp.json()["content"][0]["text"].strip()
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return {"cause": raw, "evidence": "", "impact": "", "recommendation": ""}