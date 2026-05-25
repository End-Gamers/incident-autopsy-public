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

    # 3단계: 텍스트 중간에 섞인 JSON 객체 추출 ({...}) 후 재시도
    # 중첩 괄호를 고려하여 첫 { 부터 짝이 맞는 } 까지 추출
    start = raw.find("{")
    if start != -1:
        depth = 0
        for i, ch in enumerate(raw[start:], start):
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(raw[start : i + 1])
                    except json.JSONDecodeError:
                        break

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
