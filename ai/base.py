from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod

_EMPTY_FALLBACK = {"cause": "", "evidence": "", "impact": "", "recommendation": ""}


def extract_json(raw: str) -> dict:
    """AI 응답 텍스트에서 JSON 객체를 추출하고 파싱한다.

    AI가 JSON 앞뒤에 부가 설명을 붙이거나 코드 블록으로 감싸더라도
    JSON 부분만 정확히 파싱하여 반환한다.

    Args:
        raw: AI 응답 원본 텍스트
    Returns:
        파싱된 분석 결과 딕셔너리.
        JSON 추출에 완전히 실패하면 cause 필드에 raw 텍스트를 담아 반환한다.
    """
    if not raw:
        return dict(_EMPTY_FALLBACK)

    # 1단계: 직접 파싱 시도
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass

    # 2단계: ```json ... ``` 또는 ``` ... ``` 코드 블록 제거 후 재시도
    code_block = re.search(r"```(?:json)?\s*([\s\S]+?)\s*```", raw)
    if code_block:
        try:
            return json.loads(code_block.group(1).strip())
        except json.JSONDecodeError:
            pass

    # 3단계: 문자열 인식 depth 카운터로 JSON 객체 추출
    # 큰따옴표 안의 {/}는 무시하고, 이스케이프 문자(\)도 처리
    start = raw.find("{")
    if start != -1:
        i = start
        depth = 0
        in_string = False
        while i < len(raw):
            ch = raw[i]
            if in_string:
                if ch == "\\":
                    i += 2          # 이스케이프된 문자 건너뜀
                    continue
                if ch == '"':
                    in_string = False
            else:
                if ch == '"':
                    in_string = True
                elif ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        try:
                            return json.loads(raw[start : i + 1])
                        except json.JSONDecodeError:
                            break   # 이 이상 복구 불가
            i += 1

    # 4단계: rfind 폴백 — 첫 { 부터 마지막 } 사이 추출
    start = raw.find("{")
    end = raw.rfind("}")
    if start != -1 and end > start:
        try:
            return json.loads(raw[start : end + 1])
        except json.JSONDecodeError:
            pass

    # 5단계: json_repair — \~ 등 비표준 이스케이프를 포함한 LLM 출력 자동 보정
    try:
        from json_repair import repair_json
        candidate = raw[raw.find("{"):raw.rfind("}") + 1] if raw.find("{") != -1 else raw
        repaired = json.loads(repair_json(candidate))
        if isinstance(repaired, dict) and repaired:
            return repaired
    except Exception:
        pass

    # 최종 폴백: cause에 원본 텍스트를 담아 반환
    return {"cause": raw, "evidence": "", "impact": "", "recommendation": ""}


class BaseAIClient(ABC):
    """AI 클라이언트 공통 인터페이스"""

    @abstractmethod
    def analyze(self, log_content: str) -> dict:
        """로그를 분석하고 결과를 반환한다.

        Args:
            log_content: 분석할 로그 텍스트
        Returns:
            분석 결과 딕셔너리 (cause, impact, recommendation)
        """
