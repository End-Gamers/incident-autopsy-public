import json
import os
from functools import lru_cache

import boto3
from botocore.exceptions import ClientError


# boto3 클라이언트는 스레드 안전하므로 프로세스당 한 번만 생성
@lru_cache(maxsize=1)
def _get_boto3_client():
    """boto3 S3 클라이언트 싱글턴을 반환한다."""
    return boto3.client("s3", region_name=os.getenv("AWS_REGION", "us-east-1"))


class S3Client:
    """S3 버킷에 로그·분석결과·보고서를 저장하고 조회하는 클라이언트"""

    def __init__(self):
        """환경변수에서 버킷명과 환경 prefix를 읽고 싱글턴 boto3 클라이언트를 참조한다."""
        self.bucket = os.getenv("BUCKET_NAME") or os.getenv("S3_BUCKET_NAME", "incident-autopsy-prod")
        # ENV_PREFIX가 설정되면 S3 키 앞에 prefix를 붙여 prod/dev 데이터를 격리한다
        # 예: ENV_PREFIX=dev → dev/analysis/..., dev/reports/...
        self.env_prefix = os.getenv("ENV_PREFIX", "")
        self.client = _get_boto3_client()

    def _prefix(self, path: str) -> str:
        """ENV_PREFIX가 설정된 경우 S3 키 앞에 환경 구분자를 붙인다."""
        return f"{self.env_prefix}/{path}" if self.env_prefix else path

    # ── 키 생성 헬퍼 ──

    def _analysis_key(self, incident_id: str) -> str:
        """AI 분석 결과 S3 키를 반환한다."""
        return self._prefix(f"analysis/{incident_id}/result.json")

    def _report_key(self, incident_id: str, version: int) -> str:
        """보고서 S3 키를 반환한다."""
        return self._prefix(f"reports/{incident_id}/report_v{version}.json")

    def _log_key(self, incident_id: str, filename: str) -> str:
        """원본 로그 S3 키를 반환한다."""
        return self._prefix(f"logs/{incident_id}/{filename}")

    # ── 공통 I/O 헬퍼 ──

    def _get_json(self, key: str) -> dict | None:
        """S3에서 JSON 파일을 읽어 딕셔너리로 반환한다.

        Args:
            key: S3 오브젝트 키
        Returns:
            파싱된 딕셔너리 또는 None
        """
        try:
            obj = self.client.get_object(Bucket=self.bucket, Key=key)
            return json.loads(obj["Body"].read().decode("utf-8"))
        except ClientError:
            return None

    def _put_json(self, key: str, data: dict) -> str:
        """딕셔너리를 JSON으로 직렬화하여 S3에 저장한다.

        Args:
            key: S3 오브젝트 키
            data: 저장할 딕셔너리
        Returns:
            저장된 S3 오브젝트 키
        """
        self.client.put_object(
            Bucket=self.bucket,
            Key=key,
            Body=json.dumps(data, ensure_ascii=False),
            ContentType="application/json",
        )
        return key

    def _exists(self, key: str) -> bool:
        """S3 오브젝트 존재 여부를 head_object로 확인한다 (데이터 미다운로드).

        Args:
            key: S3 오브젝트 키
        Returns:
            존재 여부
        """
        try:
            self.client.head_object(Bucket=self.bucket, Key=key)
            return True
        except ClientError:
            return False

    # ── 퍼블릭 API ──

    def upload_log(self, incident_id: str, content: bytes, filename: str) -> str:
        """원본 로그 파일을 S3에 업로드한다.

        Args:
            incident_id: 인시던트 ID
            content: 로그 파일 바이트
            filename: 원본 파일명
        Returns:
            S3 오브젝트 키
        """
        key = self._log_key(incident_id, filename)
        self.client.put_object(Bucket=self.bucket, Key=key, Body=content)
        return key

    def get_log(self, incident_id: str, filename: str) -> str | None:
        """S3에서 원본 로그 파일을 텍스트로 읽어 반환한다.

        Args:
            incident_id: 인시던트 ID
            filename: 원본 로그 파일명
        Returns:
            로그 텍스트 또는 None (S3 없음 / 파일 없음)
        """
        key = self._log_key(incident_id, filename)
        try:
            obj = self.client.get_object(Bucket=self.bucket, Key=key)
            raw = obj["Body"].read()
            for enc in ("utf-8", "cp949"):
                try:
                    return raw.decode(enc)
                except UnicodeDecodeError:
                    continue
            return raw.decode("utf-8", errors="replace")
        except ClientError:
            return None

    def save_analysis(self, incident_id: str, result: dict) -> str:
        """AI 분석 결과를 S3에 저장한다.

        Args:
            incident_id: 인시던트 ID
            result: AI 분석 결과 딕셔너리
        Returns:
            S3 오브젝트 키
        """
        return self._put_json(self._analysis_key(incident_id), result)

    def save_report(self, incident_id: str, content: dict, version: int = 1) -> str:
        """보고서를 S3에 저장한다.

        Args:
            incident_id: 인시던트 ID
            content: 보고서 내용 딕셔너리
            version: 보고서 버전 번호
        Returns:
            S3 오브젝트 키
        """
        return self._put_json(self._report_key(incident_id, version), content)

    def get_analysis(self, incident_id: str) -> dict | None:
        """S3에서 AI 분석 결과를 조회한다.

        Args:
            incident_id: 인시던트 ID
        Returns:
            분석 결과 딕셔너리 또는 None
        """
        return self._get_json(self._analysis_key(incident_id))

    def get_report(self, incident_id: str, version: int = 1) -> dict | None:
        """S3에서 보고서를 조회한다.

        Args:
            incident_id: 인시던트 ID
            version: 보고서 버전 번호
        Returns:
            보고서 딕셔너리 또는 None
        """
        return self._get_json(self._report_key(incident_id, version))

    def upload_pdf(self, incident_id: str, pdf_bytes: bytes) -> str:
        """RCA 최종 보고서 PDF를 S3에 업로드한다.

        Args:
            incident_id: 인시던트 ID
            pdf_bytes: PDF 파일 바이트
        Returns:
            S3 오브젝트 키
        """
        key = self._prefix(f"reports/{incident_id}/rca_report.pdf")
        self.client.put_object(
            Bucket=self.bucket, Key=key, Body=pdf_bytes, ContentType="application/pdf"
        )
        return key

    def generate_presigned_url(self, key: str, expires: int = 3600) -> str | None:
        """S3 오브젝트에 대한 서명된 다운로드 URL을 생성한다.

        Args:
            key: S3 오브젝트 키 (예: reports/{id}/report_v999.json)
            expires: URL 유효 시간(초), 기본 1시간
        Returns:
            Presigned URL 문자열, 실패 시 None
        """
        try:
            return self.client.generate_presigned_url(
                "get_object",
                Params={"Bucket": self.bucket, "Key": key},
                ExpiresIn=expires,
            )
        except Exception:
            return None

    def report_exists(self, incident_id: str, version: int = 1) -> bool:
        """보고서 존재 여부를 확인한다 (데이터 미다운로드).

        Args:
            incident_id: 인시던트 ID
            version: 보고서 버전 번호
        Returns:
            존재 여부
        """
        return self._exists(self._report_key(incident_id, version))
