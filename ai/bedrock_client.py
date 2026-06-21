import logging
import os

import boto3
import httpx
from botocore.config import Config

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

# cross-region inference profile ID (Haiku 4.5 — 속도 우선; 권한 오류 시 Sonnet 4.6 폴백)
_MODEL_ID = "us.anthropic.claude-haiku-4-5-20251001-v1:0"
_MODEL_ID_FALLBACK = "us.anthropic.claude-sonnet-4-6"

# Bedrock 네이티브 API 키 접두사 (콘솔에서 발급한 장기/단기 키)
_NATIVE_KEY_PREFIX = "ABSK"
_BOTO3_CONFIG = Config(read_timeout=300, connect_timeout=10)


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

            if secret:
                # 명시적 자격증명 (env 또는 MFA 세션)
                logger.debug(
                    "[Bedrock] IAM 자격증명 모드 (명시적)\n"
                    "  ACCESS_KEY_ID   : %s  REGION: %s",
                    _mask(api_key), self._region,
                )
                self.client = boto3.client(
                    "bedrock-runtime",
                    aws_access_key_id=api_key,
                    aws_secret_access_key=secret,
                    aws_session_token=token or None,
                    region_name=self._region,
                    config=_BOTO3_CONFIG,
                )
            else:
                # EC2 IAM Role — boto3가 인스턴스 메타데이터에서 자동으로 자격증명을 가져온다
                logger.debug(
                    "[Bedrock] EC2 IAM Role 모드 (자동 자격증명)  REGION: %s", self._region,
                )
                self.client = boto3.client(
                    "bedrock-runtime",
                    region_name=self._region,
                    config=_BOTO3_CONFIG,
                )

    def _call_converse(self, converse_kwargs: dict, messages: list) -> dict:
        """인증 방식에 따라 Converse API를 호출하고 응답 딕셔너리를 반환한다.
        Haiku 4.5 권한 오류(AccessDeniedException) 발생 시 Sonnet 4.6으로 자동 폴백한다.

        Args:
            converse_kwargs: modelId, system, inferenceConfig, toolConfig 등을 담은 dict
            messages: Converse API 메시지 리스트
        Returns:
            Bedrock Converse API 응답 딕셔너리
        """
        if self._native_api_key:
            return self._call_converse_native(converse_kwargs, messages)
        try:
            return self.client.converse(**converse_kwargs, messages=messages)
        except (
            self.client.exceptions.AccessDeniedException,
            self.client.exceptions.ValidationException,
        ):
            if converse_kwargs.get("modelId") == _MODEL_ID and _MODEL_ID != _MODEL_ID_FALLBACK:
                logger.warning("[Bedrock] Haiku 4.5 불가, Sonnet 4.6으로 폴백")
                converse_kwargs = {**converse_kwargs, "modelId": _MODEL_ID_FALLBACK}
                return self.client.converse(**converse_kwargs, messages=messages)
            raise

    def _stream_converse(self, converse_kwargs: dict, messages: list):
        """boto3 converse_stream으로 Bedrock 응답을 스트리밍하고 텍스트 청크를 yield한다.
        Haiku 4.5 권한 오류 시 Sonnet 4.6으로 자동 폴백한다.

        Args:
            converse_kwargs: modelId, system, inferenceConfig 등을 담은 dict
            messages: Converse API 메시지 리스트
        Yields:
            str: 스트리밍 텍스트 청크
        """
        def _do_stream(kwargs):
            """주어진 kwargs로 converse_stream을 호출하고 텍스트 청크를 yield한다."""
            resp = self.client.converse_stream(**kwargs, messages=messages)
            for event in resp["stream"]:
                if "contentBlockDelta" in event:
                    delta = event["contentBlockDelta"].get("delta", {})
                    text = delta.get("text", "")
                    if text:
                        yield text

        try:
            yield from _do_stream(converse_kwargs)
        except (
            self.client.exceptions.AccessDeniedException,
            self.client.exceptions.ValidationException,
        ):
            if converse_kwargs.get("modelId") == _MODEL_ID and _MODEL_ID != _MODEL_ID_FALLBACK:
                logger.warning("[Bedrock] Haiku 4.5 스트리밍 불가, Sonnet 4.6으로 폴백")
                fallback_kwargs = {**converse_kwargs, "modelId": _MODEL_ID_FALLBACK}
                yield from _do_stream(fallback_kwargs)
            else:
                raise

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
            timeout=300,
        )
        resp.raise_for_status()
        return resp.json()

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

        for turn in range(4):  # 최대 4회 루프 (무한루프 방지)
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

    def _call_with_system(self, system_prompt: str, user_prompt: str, use_tools: bool = True) -> str:
        """주어진 시스템 프롬프트와 사용자 프롬프트로 Bedrock을 단순 호출하고 텍스트를 반환한다.

        멀티 에이전트 파이프라인에서 에이전트별 시스템 프롬프트를 교체할 때 사용한다.

        Args:
            system_prompt: 에이전트 전용 시스템 프롬프트
            user_prompt: 에이전트 전용 사용자 프롬프트
            use_tools: Tool Use 활성화 여부 (False면 toolConfig 포함 안 함)
        Returns:
            AI 응답 텍스트
        """
        converse_kwargs: dict = {
            "modelId": _MODEL_ID,
            "system": [{"text": system_prompt}],
            "inferenceConfig": {"maxTokens": 4096},
        }
        if repo is not None and use_tools:
            converse_kwargs["toolConfig"] = _TOOL_CONFIG

        messages = [{"role": "user", "content": [{"text": user_prompt}]}]
        raw = ""

        for turn in range(4):
            response = self._call_converse(converse_kwargs, messages)
            stop_reason = response["stopReason"]
            output_msg = response["output"]["message"]
            messages.append(output_msg)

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
                    tool_results.append({
                        "toolResult": {
                            "toolUseId": tu["toolUseId"],
                            "content": [{"json": result}],
                        }
                    })
                messages.append({"role": "user", "content": tool_results})

        return raw

    def stream_with_system(self, system_prompt: str, user_prompt: str, use_tools: bool = True):
        """멀티 에이전트 파이프라인용 Bedrock 스트리밍 호출. 텍스트 청크를 yield한 뒤 최종 텍스트를 반환한다.

        tool_use가 발생한 경우 tool 처리 후 다음 턴은 비스트리밍으로 호출하고 done을 반환한다.
        boto3 경로(IAM 자격증명)에서만 스트리밍 지원. 네이티브 API 키 모드는 비스트리밍 폴백.

        Args:
            system_prompt: 에이전트 전용 시스템 프롬프트
            user_prompt: 에이전트 전용 사용자 프롬프트
            use_tools: Tool Use 활성화 여부
        Yields:
            ("chunk", str): 스트리밍 텍스트 조각
            ("done", str): 최종 완성 텍스트
        """
        converse_kwargs: dict = {
            "modelId": _MODEL_ID,
            "system": [{"text": system_prompt}],
            "inferenceConfig": {"maxTokens": 4096},
        }
        if repo is not None and use_tools:
            converse_kwargs["toolConfig"] = _TOOL_CONFIG

        messages = [{"role": "user", "content": [{"text": user_prompt}]}]

        # 네이티브 API 키이거나 tool_use 활성 시 비스트리밍 폴백
        # (tool_use 활성이면 모델이 텍스트를 먼저 출력 후 tool_use 신호를 보내는데,
        #  스트리밍은 stop_reason을 알 수 없어 텍스트만 있어도 end_turn으로 오판하기 때문)
        if self._native_api_key or (repo is not None and use_tools):
            raw = self._call_with_system(system_prompt, user_prompt, use_tools=use_tools)
            yield ("done", raw)
            return

        raw = ""
        for turn in range(4):
            if turn == 0:
                # 첫 번째 턴만 스트리밍 시도. 권한 없으면 비스트리밍 폴백.
                try:
                    for chunk in self._stream_converse(converse_kwargs, messages):
                        raw += chunk
                        yield ("chunk", chunk)
                except (
                    self.client.exceptions.AccessDeniedException,
                    self.client.exceptions.ValidationException,
                ):
                    logger.warning("[Bedrock] 스트리밍 권한 없음, 비스트리밍으로 폴백")
                    raw = self._call_with_system(system_prompt, user_prompt, use_tools=use_tools)
                    yield ("done", raw)
                    return
                # 스트리밍 후 stop_reason을 알기 위해 비스트리밍으로 한 번 더 확인 없이
                # raw에 텍스트가 담기면 end_turn으로 간주 (tool_use는 텍스트 없음)
                if raw.strip():
                    break
                # raw가 비어 있으면 tool_use 가능성 → 비스트리밍으로 재호출해 tool 처리
                response = self._call_converse(converse_kwargs, messages)
            else:
                response = self._call_converse(converse_kwargs, messages)

            stop_reason = response["stopReason"]
            output_msg = response["output"]["message"]
            messages.append(output_msg)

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
                    tool_results.append({
                        "toolResult": {
                            "toolUseId": tu["toolUseId"],
                            "content": [{"json": result}],
                        }
                    })
                messages.append({"role": "user", "content": tool_results})
                raw = ""

        yield ("done", raw.strip())

    def summarize(self, prompt: str) -> str:
        """단일 프롬프트를 받아 Bedrock Converse API 응답 텍스트를 반환한다.

        Args:
            prompt: 전달할 프롬프트 텍스트
        Returns:
            AI 응답 텍스트
        """
        converse_kwargs = {
            "modelId": _MODEL_ID,
            "inferenceConfig": {"maxTokens": 2048},
        }
        messages = [{"role": "user", "content": [{"text": prompt}]}]
        response = self._call_converse(converse_kwargs, messages)
        return response["output"]["message"]["content"][0]["text"].strip()

    def fill_report(self, template_text: str, analysis_result: dict, synthesis: dict | None = None, type_id: str = "", similar_report: dict | None = None) -> str:
        """Bedrock Converse API로 보고서 양식을 채워 완성 보고서를 반환한다.

        Args:
            template_text: 보고서 양식 텍스트
            analysis_result: 로그 분석 결과 딕셔너리
            synthesis: 종합 분석 딕셔너리 (선택)
            type_id: 보고서 타입 UUID (선택)
            similar_report: 유사 완료 보고서 정보 (선택)
        Returns:
            AI가 채운 완성 보고서 텍스트
        """
        from ai.utils import build_fill_report_prompt
        prompt = build_fill_report_prompt(template_text, analysis_result, synthesis, type_id, similar_report)
        converse_kwargs = {
            "modelId": _MODEL_ID,
            "inferenceConfig": {"maxTokens": 4096},
        }
        messages = [{"role": "user", "content": [{"text": prompt}]}]
        response = self._call_converse(converse_kwargs, messages)
        return response["output"]["message"]["content"][0]["text"].strip()
