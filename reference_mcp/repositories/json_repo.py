import json
from pathlib import Path

from reference_mcp.repositories.base import BaseReferenceRepo

# JSON 마스터 데이터 파일이 위치한 디렉토리 (이 파일 기준으로 ../data/)
DATA_DIR = Path(__file__).parent.parent / "data"


class JsonReferenceRepo(BaseReferenceRepo):
    """JSON 파일을 데이터 소스로 사용하는 레퍼런스 레포지토리 구현체.
    서버 시작 시 JSON 파일을 메모리에 1회 로드하여 O(1) 조회를 보장한다.
    """

    def __init__(self, data_dir: Path = DATA_DIR):
        """JSON 파일을 메모리에 로드하여 인덱싱된 딕셔너리로 초기화한다.

        Args:
            data_dir: JSON 마스터 데이터 파일이 위치한 디렉토리 경로
        """
        self._employees: dict[str, dict] = self._load_index(
            data_dir / "employees.json", key="employee_id"
        )
        self._transaction_codes: dict[str, dict] = self._load_index(
            data_dir / "transaction_codes.json", key="code"
        )
        self._domains: dict[str, dict] = self._load_index(
            data_dir / "domains.json", key="domain_id"
        )

    def _load_index(self, path: Path, key: str) -> dict[str, dict]:
        """JSON 파일을 읽어 지정한 키 필드로 인덱싱된 딕셔너리를 반환한다.
        키는 대문자로 정규화하여 대소문자 무시 조회를 지원한다.

        Args:
            path: JSON 파일 경로
            key: 인덱스 키로 사용할 필드명 (예: "employee_id", "code")
        Returns:
            {KEY_UPPER: record} 형태의 딕셔너리
        Raises:
            FileNotFoundError: JSON 파일이 존재하지 않는 경우
            KeyError: 레코드에 지정한 키 필드가 없는 경우
        """
        with open(path, encoding="utf-8") as f:
            records: list[dict] = json.load(f)
        return {str(r[key]).upper(): r for r in records}

    def find_employee(self, employee_id: str) -> dict | None:
        """직원 ID로 직원 정보를 조회한다 (대소문자 무시).

        Args:
            employee_id: 직원 식별자 (예: EMP001, emp001)
        Returns:
            직원 정보 딕셔너리 또는 None (미등록 시)
        """
        return self._employees.get(employee_id.upper())

    def find_transaction_code(self, code: str) -> dict | None:
        """거래코드로 거래 정보를 조회한다 (대소문자 무시).

        Args:
            code: 거래코드 (예: TXN_TRANSFER, txn_transfer)
        Returns:
            거래 정보 딕셔너리 또는 None (미등록 시)
        """
        return self._transaction_codes.get(code.upper())

    def find_domain(self, domain_id: str) -> dict | None:
        """도메인 ID로 도메인 정보를 조회한다 (대소문자 무시).

        Args:
            domain_id: 도메인 식별자 (예: DOM_BANKING, dom_banking)
        Returns:
            도메인 정보 딕셔너리 또는 None (미등록 시)
        """
        return self._domains.get(domain_id.upper())

    def list_employees(self) -> list[dict]:
        """등록된 전체 직원 목록을 반환한다.

        Returns:
            직원 정보 딕셔너리 리스트
        """
        return list(self._employees.values())

    def list_transaction_codes(self) -> list[dict]:
        """등록된 전체 거래코드 목록을 반환한다.

        Returns:
            거래코드 딕셔너리 리스트
        """
        return list(self._transaction_codes.values())

    def list_domains(self) -> list[dict]:
        """등록된 전체 도메인 목록을 반환한다.

        Returns:
            도메인 딕셔너리 리스트
        """
        return list(self._domains.values())
