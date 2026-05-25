from abc import ABC, abstractmethod


class BaseReferenceRepo(ABC):
    """레퍼런스 데이터 조회를 위한 공통 인터페이스.
    db/base.py와 동일한 ABC 패턴으로 설계되어 향후 SQLite/외부 API 구현체로 교체 가능.
    """

    @abstractmethod
    def find_employee(self, employee_id: str) -> dict | None:
        """직원 ID로 직원 정보를 조회한다.

        Args:
            employee_id: 직원 식별자 (예: EMP001)
        Returns:
            직원 정보 딕셔너리 또는 None (미등록 시)
        """

    @abstractmethod
    def find_transaction_code(self, code: str) -> dict | None:
        """거래코드로 거래 정보를 조회한다.

        Args:
            code: 거래코드 (예: TXN_TRANSFER)
        Returns:
            거래 정보 딕셔너리 또는 None (미등록 시)
        """

    @abstractmethod
    def find_domain(self, domain_id: str) -> dict | None:
        """도메인 ID로 도메인 정보를 조회한다.

        Args:
            domain_id: 도메인 식별자 (예: DOM_BANKING)
        Returns:
            도메인 정보 딕셔너리 또는 None (미등록 시)
        """

    @abstractmethod
    def list_employees(self) -> list[dict]:
        """등록된 전체 직원 목록을 반환한다.

        Returns:
            직원 정보 딕셔너리 리스트
        """

    @abstractmethod
    def list_transaction_codes(self) -> list[dict]:
        """등록된 전체 거래코드 목록을 반환한다.

        Returns:
            거래코드 딕셔너리 리스트
        """

    @abstractmethod
    def list_domains(self) -> list[dict]:
        """등록된 전체 도메인 목록을 반환한다.

        Returns:
            도메인 딕셔너리 리스트
        """
