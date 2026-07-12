import json
import logging
from collections.abc import Generator

import httpx

from ai.base import BaseAIClient, extract_json
from ai.prompts import TOOL_SYSTEM_PROMPT, build_tool_user_prompt
from ai.tool_executor import execute_tool, repo

logger = logging.getLogger(__name__)

_DEFAULT_BASE_URL = "http://localhost:11434"
_MODEL = "llama3.1:8b"

# OpenAI 호환 함수 호출 형식 (Groq와 동일한 구조)
_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "lookup_employee",
            "description": (
                "직원 ID로 직원 이름, 부서, 역할 정보를 조회합니다. "
                "로그에서 X로 시작하는 6자리 직원 ID(예: X026001)가 보이면 호출하세요."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "employee_id": {"type": "string", "description": "직원 ID (예: X026001)"},
                },
                "required": ["employee_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "lookup_transaction_code",
            "description": (
                "거래코드로 거래명, 시스템, 중요도를 조회합니다. "
                "TXN_ 접두사 거래코드(예: TXN_TRANSFER)가 보이면 호출하세요."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "code": {"type": "string", "description": "거래코드 (예: TXN_TRANSFER)"},
                },
                "required": ["code"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "lookup_domain",
            "description": (
                "도메인 ID로 도메인명, 담당팀, 주요 기능을 조회합니다. "
                "lhs 숫자 형태의 도메인 ID(예: lhs1, lhs2)가 보이면 호출하세요."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "domain_id": {"type": "string", "description": "도메인 ID (예: lhs1)"},
                },
                "required": ["domain_id"],
            },
        },
    },
]


class OllamaClient(BaseAIClient):
    """로컬 Ollama 서버를 사용하는 AI 클라이언트 (무료, 오프라인 추론).
    OpenAI 호환 API(/v1/chat/completions)를 통해 llama3.1:8b 모델로 분석하며,
    레퍼런스 레포지토리가 초기화된 경우 Function Calling으로 Tool Use를 수행한다.
    """

    def __init__(self, api_key: str = ""):
        """Ollama 클라이언트를 초기화한다.

        Args:
            api_key: Ollama 서버 기본 URL (빈 문자열이면 http://localhost:11434 사용).
                     설정 화면의 '서버 URL' 필드 값을 그대로 전달한다.
        """
        base = (api_key.rstrip("/") if api_key else _DEFAULT_BASE_URL)
        self._endpoint = f"{base}/v1/chat/completions"
        logger.debug("[Ollama] endpoint=%s model=%s", self._endpoint, _MODEL)

    def _post(self, messages: list, tools: list | None = None) -> dict:
        """Ollama chat completions 엔드포인트에 동기 POST 요청을 보내고 응답 딕셔너리를 반환한다.

        Args:
            messages: OpenAI 형식 메시지 리스트
            tools: 함수 호출 도구 스펙 리스트 (None이면 도구 없이 호출)
        Returns:
            Ollama API 응답 딕셔너리
        """
        body: dict = {"model": _MODEL, "messages": messages, "stream": False}
        if tools:
            body["tools"] = tools
        resp = httpx.post(self._endpoint, json=body, timeout=300)
        resp.raise_for_status()
        return resp.json()

    def _post_stream(self, messages: list) -> Generator[str, None, None]:
        """Ollama chat completions 엔드포인트에 스트리밍 POST 요청을 보내고 텍스트 청크를 yield한다.

        Args:
            messages: OpenAI 형식 메시지 리스트
        Yields:
            str: 스트리밍 텍스트 조각
        """
        body = {"model": _MODEL, "messages": messages, "stream": True}
        with httpx.stream("POST", self._endpoint, json=body, timeout=300) as resp:
            resp.raise_for_status()
            for line in resp.iter_lines():
                if not line.startswith("data: "):
                    continue
                data = line[6:]
                if data.strip() == "[DONE]":
                    break
                try:
                    chunk = json.loads(data)
                    delta = chunk["choices"][0]["delta"].get("content") or ""
                    if delta:
                        yield delta
                except (json.JSONDecodeError, KeyError, IndexError):
                    continue

    def analyze(self, log_content: str) -> dict:
        """Ollama로 로그를 분석하고 결과를 반환한다.
        레퍼런스 레포지토리가 초기화된 경우 Function Calling 루프를 통해
        직원 ID / 거래코드 / 도메인 ID 정보를 AI 분석에 자동 반영한다.

        Args:
            log_content: 분석할 로그 텍스트
        Returns:
            분석 결과 딕셔너리 (severity, title, summary, cause, evidence,
                              affected_components, impact, priority_actions, recommendation)
        """
        messages = [
            {"role": "system", "content": TOOL_SYSTEM_PROMPT},
            {"role": "user", "content": build_tool_user_prompt(log_content)},
        ]
        tools = _TOOLS if repo is not None else None
        raw = ""

        for turn in range(10):  # 최대 10회 루프 (무한루프 방지)
            response = self._post(messages, tools=tools)
            choice = response["choices"][0]
            finish_reason = choice.get("finish_reason") or "stop"

            logger.debug("[Ollama] turn=%d finish_reason=%s", turn, finish_reason)

            if finish_reason in ("stop", "length"):
                raw = (choice["message"].get("content") or "").strip()
                break

            if finish_reason == "tool_calls":
                messages.append(choice["message"])
                for tc in (choice["message"].get("tool_calls") or []):
                    fn = tc.get("function", {})
                    try:
                        tool_input = json.loads(fn.get("arguments", "{}"))
                    except json.JSONDecodeError:
                        tool_input = {}
                    result = execute_tool(fn.get("name", ""), tool_input)
                    logger.debug("[Ollama Tool] %s(%s) → %s", fn.get("name"), tool_input, result)
                    messages.append({
                        "role": "tool",
                        "tool_call_id": tc.get("id", ""),
                        "content": json.dumps(result, ensure_ascii=False),
                    })

        return extract_json(raw)

    def _call_with_system(self, system_prompt: str, user_prompt: str, use_tools: bool = True) -> str:
        """주어진 시스템·사용자 프롬프트로 Ollama를 단순 호출하고 텍스트를 반환한다.

        멀티 에이전트 파이프라인에서 에이전트별 시스템 프롬프트를 교체할 때 사용한다.

        Args:
            system_prompt: 에이전트 전용 시스템 프롬프트
            user_prompt: 에이전트 전용 사용자 프롬프트
            use_tools: Tool Use 활성화 여부 (False면 tools 미포함)
        Returns:
            AI 응답 텍스트
        """
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        tools = _TOOLS if (repo is not None and use_tools) else None
        raw = ""

        for turn in range(10):
            response = self._post(messages, tools=tools)
            choice = response["choices"][0]
            finish_reason = choice.get("finish_reason") or "stop"

            if finish_reason in ("stop", "length"):
                raw = (choice["message"].get("content") or "").strip()
                break

            if finish_reason == "tool_calls":
                messages.append(choice["message"])
                for tc in (choice["message"].get("tool_calls") or []):
                    fn = tc.get("function", {})
                    try:
                        tool_input = json.loads(fn.get("arguments", "{}"))
                    except json.JSONDecodeError:
                        tool_input = {}
                    result = execute_tool(fn.get("name", ""), tool_input)
                    messages.append({
                        "role": "tool",
                        "tool_call_id": tc.get("id", ""),
                        "content": json.dumps(result, ensure_ascii=False),
                    })

        return raw

    def stream_with_system(self, system_prompt: str, user_prompt: str, use_tools: bool = True) -> Generator[tuple[str, str], None, None]:
        """멀티 에이전트 파이프라인용 Ollama 스트리밍 호출. 텍스트 청크를 yield한 뒤 최종 텍스트를 반환한다.

        Tool Use가 활성화된 경우 tool_calls 처리 단순화를 위해 비스트리밍으로 동작한다.

        Args:
            system_prompt: 에이전트 전용 시스템 프롬프트
            user_prompt: 에이전트 전용 사용자 프롬프트
            use_tools: Tool Use 활성화 여부
        Yields:
            ("chunk", str): 스트리밍 텍스트 조각
            ("done", str): 최종 완성 텍스트
        """
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]

        # Tool Use 활성 시 비스트리밍으로 처리 (tool_calls 처리 단순화)
        if repo is not None and use_tools:
            raw = self._call_with_system(system_prompt, user_prompt, use_tools=True)
            yield ("done", raw)
            return

        raw = ""
        for chunk in self._post_stream(messages):
            raw += chunk
            yield ("chunk", chunk)
        yield ("done", raw.strip())

    def fill_report(self, template_text: str, analysis_result: dict, synthesis: dict | None = None, type_id: str = "", similar_report: dict | None = None) -> str:
        """Ollama로 보고서 양식을 채워 완성 보고서를 반환한다.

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
        response = self._post([{"role": "user", "content": prompt}])
        return (response["choices"][0]["message"].get("content") or "").strip()
