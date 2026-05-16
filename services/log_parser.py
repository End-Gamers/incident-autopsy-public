import os

MAX_FILE_SIZE = 10 * 1024 * 1024  # 10MB
ALLOWED_EXTENSIONS = {".log", ".txt"}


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
        ext = os.path.splitext(filename)[1].lower()
        if ext not in ALLOWED_EXTENSIONS:
            raise ValueError(".log, .txt 파일만 업로드 가능합니다.")

        if len(file_content) > MAX_FILE_SIZE:
            raise ValueError("파일 크기가 10MB를 초과합니다.")

        try:
            return file_content.decode("utf-8")
        except UnicodeDecodeError:
            return file_content.decode("cp949", errors="replace")
