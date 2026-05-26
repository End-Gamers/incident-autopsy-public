import logging
import os

import boto3

from ai.base import BaseAIClient, extract_json
from ai.prompts import TOOL_SYSTEM_PROMPT, build_tool_user_prompt
from ai.tool_executor import execute_tool, repo

logger = logging.getLogger(__name__)

# ── Bedrock Tool 스펙 정의 ──────────────────────────────────────────────────
_TOOL_CONFIG = {
    "tools": [
        {
            "toolSpec": {
                "name": "lookup_employee",
                "description": (
                    "직원 ID로 직원 이름, 부서, 역할 정보를 조회합니다. "
                    "로그에서 X로 시작하는 6자리 직원 ID(예: X026001)가 보이면 호출하세요."
                ),
                "inputSchema": {
                    "json": {
                        "type": "object",
                        "properties": {
                            "employee_id": {"type": "string", "description": "직원 ID (예: X026001)"}
                        },
                        "required": ["employee_id"],
                    }
                },
            }
        },
        {
            "toolSpec": {
                "name": "lookup_transaction_code",
                "description": (
                    "거래코드로 거래명, 시스템, 중요도를 조회합니다. "
                    "TXN_ 접두사 거래코드(예: TXN_TRANSFER)가 보이면 호출하세요."
                ),
                "inputSchema": {
                    "json": {
                        "type": "object",
                        "properties": {
                            "code": {"type": "string", "description": "거래코드 (예: TXN_TRANSFER)"}
                        },
                        "required": ["code"],
                    }
                },
            }
        },
        {
            "toolSpec": {
                "name": "lookup_domain",
                "description": (
                    "도메인 ID로 도메인명, 담당팀, 주요 기능을 조회합니다. "
                    "lhs 숫자 형태의 도메인 ID(예: lhs1, lhs2)가 보이면 호출하세요."
                ),
                "inputSchema": {
                    "json": {
                        "type": "object",
                        "properties": {
                            "domain_id": {"type": "string", "description": "도메인 ID (예: lhs1)"}
                        },
                        "required": ["domain_id"],
                    }
                },
            }
        },
    ]
}

# cross-region inference profile ID (Claude Sonnet 4.6)
_MODEL_ID = "us.anthropic.claude-sonnet-4-6"


def _mask(v: str) -> str:
    """자격증명 값을 앞 4자만 보이고 나머지를 마스킹한다."""
    if not v:
        return "None"
    return (v[:4] + "****") if len(v) > 4 else "****"


class BedrockClient(BaseAIClient):
    """AWS Bedrock Converse API를 사용하는 AI 클라이언트.
    로그 분석 중 직원 ID / 거래코드 / 도메인 ID 발견 시 Tool Use로 레퍼런스 데이터를 자동 조회한다.
    """

    def __init__(self, api_key: str, secret: str | None = None, token: str | None = None):
        """Bedrock 클라이언트를 초기화한다.

        Args:
            api_key: AWS Access Key ID.
            secret: AWS Secret Access Key. None이면 AWS_SECRET_ACCESS_KEY 환경변수에서 읽는다.
            token: AWS Session Token (MFA 임시 자격증명). None이면 AWS_SESSION_TOKEN 환경변수에서 읽는다.
        """
        secret = secret or os.getenv("AWS_SECRET_ACCESS_KEY", "")
        token = token or os.getenv("AWS_SESSION_TOKEN", "")
        region = os.getenv("BEDROCK_REGION", os.getenv("AWS_REGION", "us-east-1"))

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
        레퍼런스 레포지토리가 초기화된 경우 Tool Use 루프를 통해
        직원 ID / 거래코드 / 도메인 ID 정보를 AI 분석에 자동 반영한다.

        Args:
            log_content: 분석할 로그 텍스트
        Returns:
            분석 결과 딕셔너리 (cause, evidence, impact, recommendation)
        """
        messages = [
            {
                "role": "user",
                "content": [{"text": build_tool_user_prompt(log_content)}],
            }
        ]

        # repo가 없으면 toolConfig 없이 기존 방식으로 동작
        converse_kwargs: dict = {
            "modelId": _MODEL_ID,
            "system": [{"text": TOOL_SYSTEM_PROMPT}],
            "inferenceConfig": {"maxTokens": 4096},
        }
        if repo is not None:
            converse_kwargs["toolConfig"] = _TOOL_CONFIG

        raw = ""

        for turn in range(10):  # 최대 10회 루프 (무한루프 방지)
            response = self.client.converse(**converse_kwargs, messages=messages)
            stop_reason = response["stopReason"]
            output_msg = response["output"]["message"]
            messages.append(output_msg)

            logger.debug("[Bedrock] turn=%d stop_reason=%s", turn, stop_reason)

            if stop_reason == "end_turn":
                raw = output_msg["content"][0]["text"].strip()
                break

            if stop_reason == "tool_use":
                tool_results = []
                for block in output_msg["content"]:
                    if "toolUse" not in block:
                        continue
                    tu = block["toolUse"]
                    result = execute_tool(tu["name"], tu["input"])
                    logger.debug(
                        "[Bedrock Tool] %s(%s) → %s",
                        tu["name"], tu["input"], result,
                    )
                    tool_results.append({
                        "toolResult": {
                            "toolUseId": tu["toolUseId"],
                            "content": [{"json": result}],
                        }
                    })
                messages.append({"role": "user", "content": tool_results})

        return extract_json(raw)
