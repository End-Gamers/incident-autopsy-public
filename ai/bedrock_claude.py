import json
import os
import boto3
from ai.base import BaseAIClient


class BedrockClaudeClient(BaseAIClient):
    """AWS Bedrock의 Claude 4.6 Sonnet 모델을 호출하는 클라이언트"""

    MODEL_ID = "us.anthropic.claude-sonnet-4-6"

    def __init__(self, api_key: str = ""):
        """Bedrock 런타임 클라이언트를 초기화한다.

        Args:
            api_key: 미사용 (IAM 역할로 인증). 인터페이스 호환용 파라미터.
        """
        self.client = boto3.client(
            "bedrock-runtime",
            region_name=os.getenv("AWS_REGION", "us-east-1"),
        )

    def analyze(self, log_content: str) -> dict:
        """Bedrock Claude에 로그 분석을 요청하고 결과를 반환한다.

        Args:
            log_content: 분석할 로그 텍스트
        Returns:
            분석 결과 딕셔너리 (cause, evidence, impact, recommendation)
        """
        prompt = self._build_prompt(log_content)

        response = self.client.invoke_model(
            modelId=self.MODEL_ID,
            body=json.dumps({
                "anthropic_version": "bedrock-2023-05-31",
                "max_tokens": 4096,
                "messages": [{"role": "user", "content": prompt}],
            }),
        )

        body = json.loads(response["body"].read())
        text = body["content"][0]["text"]
        return self._parse_response(text)

    def _build_prompt(self, log_content: str) -> str:
        """분석 요청 프롬프트를 생성한다.

        Args:
            log_content: 분석할 로그 텍스트
        Returns:
            완성된 프롬프트 문자열
        """
        return f"""다음 운영 장애 로그를 분석하고 아래 JSON 형식으로만 응답하세요.

{{
  "cause": "장애 근본 원인 (1~2문장)",
  "evidence": "원인 판단 근거 (로그에서 발견한 핵심 내용)",
  "impact": "서비스 영향 범위",
  "recommendation": "즉시 조치사항 및 재발 방지 방안"
}}

로그:
{log_content}"""

    def _parse_response(self, text: str) -> dict:
        """Claude 응답 텍스트에서 JSON을 추출한다.

        Args:
            text: Claude 응답 원문
        Returns:
            파싱된 분석 결과 딕셔너리
        """
        try:
            start = text.find("{")
            end = text.rfind("}") + 1
            return json.loads(text[start:end])
        except Exception:
            return {
                "cause": text,
                "evidence": "",
                "impact": "",
                "recommendation": "",
            }
