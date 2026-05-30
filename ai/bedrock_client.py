import logging
import os

import boto3
import httpx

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

# Bedrock 네이티브 API 키 접두사 (콘솔에서 발급한 장기/단기 키)
_NATIVE_KEY_PREFIX = "ABSK"


def _mask(v: str) -> str:
    """자격증명 값을 앞 4자만 보이고 나머지를 마스킹한다."""
    if not v:
        return "None"
    return (v[:4] + "****") if len(v) > 4 else "****"


class BedrockClient(BaseAIClient):
    """AWS Bedrock Converse API를 사용하는 AI 클라이언트.
    IAM 자격증명(Access Key) 또는 Bedrock 네이티브 API 키(ABSK 접두사) 두 가지 인증을 지원한다.
    로그 분석 중 직원 ID / 거래코드 / 도메인 ID 발견 시 Tool Use로 레퍼런스 데이터를 자동 조회한다.
    """

    def __init__(self, api_key: str, secret: str | None = None, token: str | None = None):
        """Bedrock 클라이언트를 초기화한다.

        Args:
            api_key: Bedrock 네이티브 API 키(ABSK 접두사) 또는 AWS Access Key ID.
            secret: AWS Secret Access Key. None이면 AWS_SECRET_ACCESS_KEY 환경변수에서 읽는다.
                    네이티브 API 키 사용 시 무시된다.
            token: AWS Session Token (MFA 임시 자격증명). None이면 AWS_SESSION_TOKEN 환경변수에서 읽는다.
                   네이티브 API 키 사용 시 무시된다.
        """
        self._region = os.getenv("BEDROCK_REGION", os.getenv("AWS_REGION", "us-east-1"))

        if not api_key:
            raise ValueError("Bedrock API 키 또는 AWS_ACCESS_KEY_ID가 설정되지 않았습니다.")

        if api_key.startswith(_NATIVE_KEY_PREFIX):
            # Bedrock 네이티브 API 키 (콘솔 장기/단기 키) — httpx Basic Auth 사용
            self._native_api_key = api_key
            self.client = None
            logger.debug(
                "[Bedrock] 네이티브 API 키 모드  KEY=%s  REGION=%s  MODEL=%s",
                _mask(api_key), self._region, _MODEL_ID,
            )
        else:
            # IAM 자격증명 — boto3 SigV4 사용
            self._native_api_key = None
            secret = secret or os.getenv("AWS_SECRET_ACCESS_KEY", "")
            token = token or os.getenv("AWS_SESSION_TOKEN", "")

            logger.debug(
                "[Bedrock] IAM 자격증명 모드\n"
                "  ACCESS_KEY_ID   : %s (길이 %d)\n"
                "  SECRET_ACCESS_KEY: %s (길이 %d)\n"
                "  SESSION_TOKEN   : %s (길이 %d)\n"
                "  REGION          : %s  MODEL_ID: %s",
                _mask(api_key), len(api_key),
                _mask(secret), len(secret),
                _mask(token), len(token),
                self._region, _MODEL_ID,
            )

            if not secret:
                raise ValueError("AWS_SECRET_ACCESS_KEY가 설정되지 않았습니다.")

            self.client = boto3.client(
                "bedrock-runtime",
                aws_access_key_id=api_key,
                aws_secret_access_key=secret,
                aws_session_token=token or None,
                region_name=self._region,
            )

    def _call_converse(self, converse_kwargs: dict, messages: list) -> dict:
        """인증 방식에 따라 Converse API를 호출하고 응답 딕셔너리를 반환한다.

        Args:
            converse_kwargs: modelId, system, inferenceConfig, toolConfig 등을 담은 dict
            messages: Converse API 메시지 리스트
        Returns:
            Bedrock Converse API 응답 딕셔너리
        """
        if self._native_api_key:
            return self._call_converse_native(converse_kwargs, messages)
        return self.client.converse(**converse_kwargs, messages=messages)

    def _call_converse_native(self, converse_kwargs: dict, messages: list) -> dict:
        """Bedrock 네이티브 API 키로 Converse API를 httpx Basic Auth로 직접 호출한다.

        Args:
            converse_kwargs: modelId, system, inferenceConfig, toolConfig 등을 담은 dict
            messages: Converse API 메시지 리스트
        Returns:
            Bedrock Converse API 응답 딕셔너리
        """
        model_id = converse_kwargs["modelId"]
        body = {k: v for k, v in converse_kwargs.items() if k != "modelId"}
        body["messages"] = messages

        url = f"https://bedrock-runtime.{self._region}.amazonaws.com/model/{model_id}/converse"
        resp = httpx.post(
            url,
            json=body,
            headers={
                "Authorization": f"Basic {self._native_api_key}",
                "Content-Type": "application/json",
            },
            timeout=120,
        )
        resp.raise_for_status()
        return resp.json()

    def analyze(self, log_content: str, rag_context: str | None = None) -> dict:
        """Bedrock Converse API로 로그를 분석하고 결과를 반환한다.
        레퍼런스 레포지토리가 초기화된 경우 Tool Use 루프를 통해
        직원 ID / 거래코드 / 도메인 ID 정보를 AI 분석에 자동 반영한다.

        Args:
            log_content: 분석할 로그 텍스트
            rag_context: 유사 과거 사례 컨텍스트 (없으면 None)
        Returns:
            분석 결과 딕셔너리 (cause, evidence, impact, recommendation)
        """
        messages = [
            {
                "role": "user",
                "content": [{"text": build_tool_user_prompt(log_content, rag_context=rag_context)}],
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
            response = self._call_converse(converse_kwargs, messages)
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
