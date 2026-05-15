class LogParser:
    """제니퍼 AMP 로그 파일을 파싱하는 서비스"""

    def parse(self, file_content: bytes, filename: str) -> str:
        """업로드된 로그 파일을 읽어 텍스트로 변환한다.

        Args:
            file_content: 업로드된 파일의 바이트 데이터
            filename: 파일명 (확장자 유효성 검사에 사용)
        Returns:
            파싱된 로그 텍스트
        Raises:
            ValueError: 지원하지 않는 파일 형식이거나 크기 초과 시
        """
        pass
