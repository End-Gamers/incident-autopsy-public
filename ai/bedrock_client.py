import json
import logging
import os

import boto3

from ai.base import BaseAIClient

logger = logging.getLogger(__name__)

# ── 레퍼런스 레포지토리 싱글턴 ──────────────────────────────────────────────
# reference_mcp 패키지가 없거나 JSON 파일이 없어도 분석은 정상 동작한다.
try:
    from reference_mcp.repositories.json_repo import JsonReferenceRepo
    _repo = JsonReferenceRepo()
    logger.debug("[Bedrock] reference_mcp 레포지토리 초기화 완료")
except Exception as _e:
    _repo = None
    logger.warning("[Bedrock] reference_mcp 사용 불가 — Tool Use 비활성화 (%s)", _e)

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

# ── v2: 시스템 프롬프트 (역할 · 응답 규칙 · 심각도 기준 · Tool Use 지침) ────────
_SYSTEM_PROMPT = """당신은 시니어 백엔드 엔지니어이자 SRE(Site Reliability Engineer)입니다.
운영 시스템에서 수집된 에러 로그를 분석하여 구조화된 장애 분석 리포트를 생성합니다.

[응답 규칙]
- 반드시 JSON 객체 하나만 반환하세요. 코드 블록(```)이나 부가 설명을 절대 포함하지 마세요.
- 각 필드는 풍부하고 구체적으로 작성하세요. 단순 한 줄 요약은 허용되지 않습니다.
- 타임스탬프, 에러코드, 스택트레이스 등 로그의 구체적 단서를 반드시 인용하세요.

[심각도 기준]
- CRITICAL: 서비스 전체 장애 또는 데이터 손실 위험
- HIGH: 주요 기능 장애, 다수 사용자 영향
- MEDIUM: 일부 기능 장애, 제한적 영향
- LOW: 경미한 오류, 성능 저하

[Tool Use 지침]
- 로그에서 X로 시작하는 6자리 직원 ID(예: X026001)가 발견되면 lookup_employee를 호출하세요.
- TXN_ 접두사 거래코드(예: TXN_TRANSFER)가 발견되면 lookup_transaction_code를 호출하세요.
- lhs 숫자 형태 도메인 ID(예: lhs1)가 발견되면 lookup_domain을 호출하세요.
- 조회 결과는 title, cause, evidence, affected_components, impact 분석에 반영하세요."""

# ── v2: 사용자 프롬프트 템플릿 (분석 요청 + 병합 스키마) ────────────────────────
_USER_PROMPT_TEMPLATE = """아래 로그를 분석하여 다음 JSON 형식으로만 응답하세요.

{{
  "severity": "CRITICAL|HIGH|MEDIUM|LOW 중 하나",
  "title": "장애를 한 줄로 설명하는 제목 (한국어, 60자 이내)",
  "summary": "비기술적 이해관계자를 위한 2~3문장 요약 (한국어)",
  "cause": "기술적 근본 원인 2~3문장. 어떤 컴포넌트에서 무슨 오류가 발생했는지, 오류의 연쇄 관계까지 포함할 것.",
  "evidence": "원인 추정 근거. 로그에서 발견한 타임스탬프·에러코드·스택트레이스·수치를 직접 인용하여 3~5개 항목으로 기술할 것.",
  "affected_components": ["영향받는 시스템 컴포넌트1", "컴포넌트2"],
  "impact": "영향 범위. 어느 서비스·도메인이 영향받았는지, 트랜잭션 유형, 예상 사용자 피해를 구체적으로 기술할 것.",
  "priority_actions": ["즉시 해야 할 조치사항1", "조치사항2", "조치사항3"],
  "recommendation": "장기 재발 방지 방안. 단기 개선(2단계)·장기 구조 개선(3단계)으로 구분하여 각 단계를 2문장 이상 기술할 것."
}}

[로그 내용]
{log_content}"""

# cross-region inference profile ID (Claude Sonnet 4.6)
_MODEL_ID = "us.anthropic.claude-sonnet-4-6"


def _execute_tool(tool_name: str, tool_input: dict) -> dict:
    """Bedrock이 요청한 Tool을 실행하고 결과를 반환한다.

    Args:
        tool_name: 호출할 Tool 이름 (lookup_employee / lookup_transaction_code / lookup_domain)
        tool_input: Tool 입력 파라미터 딕셔너리
    Returns:
        조회 결과 딕셔너리 또는 오류 메시지 딕셔너리
    """
    if _repo is None:
        return {"error": "레퍼런스 데이터를 사용할 수 없습니다."}

    if tool_name == "lookup_employee":
        result = _repo.find_employee(tool_input.get("employee_id", ""))
    elif tool_name == "lookup_transaction_code":
        result = _repo.find_transaction_code(tool_input.get("code", ""))
    elif tool_name == "lookup_domain":
        result = _repo.find_domain(tool_input.get("domain_id", ""))
    else:
        return {"error": f"알 수 없는 Tool: {tool_name}"}

    if result is None:
        key_value = next(iter(tool_input.values()), "")
        return {"error": f"'{key_value}'에 해당하는 정보를 찾을 수 없습니다."}
    return result


class BedrockClient(BaseAIClient):
    """AWS Bedrock Converse API를 사용하는 AI 클라이언트.
    로그 분석 중 직원 ID / 거래코드 / 도메인 ID 발견 시 Tool Use로 레퍼런스 데이터를 자동 조회한다.
    """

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
                "content": [{"text": _USER_PROMPT_TEMPLATE.format(log_content=log_content)}],
            }
        ]

        # _repo가 없으면 toolConfig 없이 기존 방식으로 동작
        converse_kwargs: dict = {
            "modelId": _MODEL_ID,
            "system": [{"text": _SYSTEM_PROMPT}],
            "inferenceConfig": {"maxTokens": 4096},
        }
        if _repo is not None:
            converse_kwargs["toolConfig"] = _TOOL_CONFIG

        raw = ""

        for turn in range(10):  # 최대 10회 루프 (무한루프 방지)
            response = self.client.converse(**converse_kwargs, messages=messages)
            stop_reason = response["stopReason"]
            output_msg = response["output"]["message"]
            messages.append(output_msg)

            logger.debug("[Bedrock] turn=%d stop_reason=%s", turn, stop_reason)

            if stop_reason == "end_turn":
                # AI가 최종 답변 반환
                raw = output_msg["content"][0]["text"].strip()
                break

            if stop_reason == "tool_use":
                # AI가 Tool 호출 요청 → 실행 후 결과 반환
                tool_results = []
                for block in output_msg["content"]:
                    if "toolUse" not in block:
                        continue
                    tu = block["toolUse"]
                    result = _execute_tool(tu["name"], tu["input"])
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

        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return {"cause": raw, "evidence": "", "impact": "", "recommendation": ""}
