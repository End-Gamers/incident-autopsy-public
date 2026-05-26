import json
import logging
import os

from cryptography.fernet import Fernet

logger = logging.getLogger(__name__)

_KEY_FILE = ".aws_cred_key"


def _load_or_create_fernet() -> Fernet:
    """Fernet 암호화 키를 환경변수 또는 파일에서 로드하고, 없으면 새로 생성한다."""
    env_key = os.getenv("AWS_CRED_SECRET_KEY", "").strip()
    if env_key:
        return Fernet(env_key.encode())
    if os.path.exists(_KEY_FILE):
        with open(_KEY_FILE, "rb") as f:
            return Fernet(f.read().strip())
    key = Fernet.generate_key()
    with open(_KEY_FILE, "wb") as f:
        f.write(key)
    logger.info("[AwsCredentials] 새 Fernet 암호화 키를 생성하여 %s에 저장했습니다.", _KEY_FILE)
    return Fernet(key)


_fernet = _load_or_create_fernet()


class AwsCredentialsService:
    """AWS 임시 자격증명을 Fernet 대칭 암호화로 보호하는 서비스"""

    def encrypt(self, credentials: dict) -> str:
        """자격증명 딕셔너리를 암호화하여 URL-safe base64 문자열로 반환한다.

        Args:
            credentials: access_key_id, secret_access_key, session_token 딕셔너리
        Returns:
            Fernet 암호화된 base64 문자열
        """
        return _fernet.encrypt(json.dumps(credentials).encode()).decode()

    def decrypt(self, token: str) -> dict:
        """암호화된 문자열을 복호화하여 자격증명 딕셔너리를 반환한다.

        Args:
            token: Fernet 암호화된 base64 문자열
        Returns:
            access_key_id, secret_access_key, session_token 딕셔너리
        Raises:
            cryptography.fernet.InvalidToken: 복호화 실패 시
        """
        return json.loads(_fernet.decrypt(token.encode()).decode())
