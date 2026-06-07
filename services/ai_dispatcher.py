from ai.bedrock_client import BedrockClient
from ai.claude_client import ClaudeClient
from ai.gemini_client import GeminiClient
from ai.grok_client import GrokClient
from ai.groq_client import GroqClient
from ai.openai_client import OpenAIClient


class AIDispatcher:
    """선택된 AI 제공사에 맞는 클라이언트를 호출하는 디스패처"""

    def dispatch(
        self,
        provider: str,
        log_content: str,
        api_key: str,
        aws_credentials: dict | None = None,
    ) -> dict:
        """AI 제공사에 로그 분석 요청을 전달하고 결과를 반환한다.

        Args:
            provider: AI 제공사 식별자 (claude/grok/groq/gemini/openai/bedrock)
            log_content: 분석할 로그 텍스트
            api_key: 해당 제공사의 API 키 (bedrock은 네이티브 API 키 또는 AWS Access Key ID)
            aws_credentials: Bedrock IAM 임시 자격증명 딕셔너리
                             (access_key_id, secret_access_key, session_token)
        Returns:
            분석 결과 딕셔너리 (cause, evidence, impact, recommendation)
        Raises:
            ValueError: 지원하지 않는 제공사인 경우
        """
        clients = {
            "claude": ClaudeClient,
            "grok": GrokClient,
            "groq": GroqClient,
            "gemini": GeminiClient,
            "openai": OpenAIClient,
            "bedrock": BedrockClient,
        }
        if provider not in clients:
            raise ValueError(f"지원하지 않는 AI 제공사입니다: {provider}")

        if provider == "bedrock" and aws_credentials:
            client = BedrockClient(
                api_key,
                secret=aws_credentials.get("secret_access_key"),
                token=aws_credentials.get("session_token"),
            )
        else:
            client = clients[provider](api_key)
        return client.analyze(log_content)

    def dispatch_fill_report(
        self, provider: str, template_text: str, analysis_result: dict,
        api_key: str, ai_guidance: str = "", type_id: str = "",
        similar_report: dict | None = None,
    ) -> str:
        """AI 제공사에 보고서 양식 채우기 요청을 전달하고 완성 텍스트를 반환한다.

        Args:
            provider: AI 제공사 식별자
            template_text: 보고서 양식 텍스트
            analysis_result: 로그 분석 결과 딕셔너리
            api_key: 해당 제공사의 API 키
            ai_guidance: 종합 분석에서 추출한 보고서 작성 지침 (선택)
            type_id: 생성 대상 보고서 타입 UUID (선택)
            similar_report: 유사 완료 보고서 정보 (선택)
        Returns:
            AI가 채운 완성 보고서 텍스트
        """
        from ai.claude_client import ClaudeClient
        from ai.grok_client import GrokClient
        from ai.groq_client import GroqClient
        from ai.gemini_client import GeminiClient
        from ai.openai_client import OpenAIClient
        clients = {
            "claude": ClaudeClient,
            "grok": GrokClient,
            "groq": GroqClient,
            "gemini": GeminiClient,
            "openai": OpenAIClient,
        }
        if provider not in clients:
            raise ValueError(f"지원하지 않는 AI 제공사입니다: {provider}")
        client = clients[provider](api_key)
        return client.fill_report(template_text, analysis_result, ai_guidance, type_id, similar_report)
