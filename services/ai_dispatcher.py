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
        rag_context: str | None = None,
    ) -> dict:
        """AI 제공사에 로그 분석 요청을 전달하고 결과를 반환한다.

        Args:
            provider: AI 제공사 식별자 (claude/grok/groq/gemini/openai/bedrock)
            log_content: 분석할 로그 텍스트
            api_key: 해당 제공사의 API 키 (bedrock은 네이티브 API 키 또는 AWS Access Key ID)
            aws_credentials: Bedrock IAM 임시 자격증명 딕셔너리
                             (access_key_id, secret_access_key, session_token)
            rag_context: 유사 과거 사례 컨텍스트 (있으면 프롬프트 앞에 삽입)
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
        return client.analyze(log_content, rag_context=rag_context)
