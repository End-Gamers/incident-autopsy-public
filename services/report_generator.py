class ReportGenerator:
    """AI 분석 결과를 보고서 형식으로 변환하는 서비스"""

    def generate(self, analysis_result: dict, log_filename: str, ai_provider: str) -> str:
        """AI 분석 결과를 받아 보고서 텍스트를 생성한다.

        Args:
            analysis_result: AI 분석 결과 딕셔너리 (cause, impact, recommendation)
            log_filename: 분석에 사용된 로그 파일명
            ai_provider: 분석에 사용된 AI 제공사 식별자
        Returns:
            포맷이 적용된 보고서 텍스트
        """
        pass
