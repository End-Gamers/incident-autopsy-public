from __future__ import annotations
from abc import ABC, abstractmethod


class BaseDBRepo(ABC):
    """DB 레포지토리 공통 인터페이스"""

    @abstractmethod
    def init_db(self):
        """데이터베이스 및 테이블을 초기화한다."""

    # ── incident_reports ──

    @abstractmethod
    def create_incident(self, data: dict) -> str:
        """장애 분석 이력을 생성하고 생성된 ID를 반환한다.

        Args:
            data: 이력 데이터 딕셔너리
        Returns:
            생성된 이력 ID (UUID)
        """

    @abstractmethod
    def get_incidents(self) -> list:
        """장애 분석 이력 목록을 최신순으로 반환한다.

        Returns:
            이력 딕셔너리 리스트 (generated_report_count 포함)
        """

    @abstractmethod
    def get_incident(self, incident_id: str) -> dict | None:
        """특정 장애 분석 이력을 반환한다.

        Args:
            incident_id: 이력 UUID
        Returns:
            이력 딕셔너리 또는 None
        """

    @abstractmethod
    def update_incident(self, incident_id: str, data: dict):
        """장애 분석 이력을 수정한다.

        Args:
            incident_id: 이력 UUID
            data: 수정할 필드 딕셔너리
        """

    @abstractmethod
    def delete_incident(self, incident_id: str):
        """장애 분석 이력과 연관된 생성 보고서를 삭제한다.

        Args:
            incident_id: 이력 UUID
        """

    @abstractmethod
    def get_incident_log_bytes(self, incident_id: str) -> dict | None:
        """특정 이력의 원본 로그 파일 바이트를 반환한다 (다운로드용).

        Args:
            incident_id: 이력 UUID
        Returns:
            {log_filename, log_file_bytes, log_file_mime} 딕셔너리 또는 None
        """

    # ── api_settings ──

    @abstractmethod
    def get_api_key(self, provider: str) -> str | None:
        """특정 AI 제공사의 API 키를 반환한다.

        Args:
            provider: AI 제공사 식별자
        Returns:
            API 키 문자열 또는 None
        """

    @abstractmethod
    def get_all_api_keys(self) -> dict:
        """저장된 모든 AI API 키를 반환한다 (마스킹 없음).

        Returns:
            제공사별 API 키 딕셔너리
        """

    @abstractmethod
    def save_api_keys(self, settings: dict):
        """AI API 키를 저장한다. 빈 값이면 해당 키를 삭제한다.

        Args:
            settings: 제공사별 API 키 딕셔너리
        """

    # ── report_types ──

    @abstractmethod
    def create_report_type(self, name: str, content: str) -> str:
        """보고서 타입을 등록하고 생성된 ID를 반환한다.

        Args:
            name: 파일명 (타입명)
            content: 파일 내용 (템플릿)
        Returns:
            생성된 타입 ID (UUID)
        """

    @abstractmethod
    def get_report_types(self) -> list:
        """등록된 보고서 타입 목록을 반환한다.

        Returns:
            타입 딕셔너리 리스트
        """

    @abstractmethod
    def get_report_type(self, type_id: str) -> dict | None:
        """특정 보고서 타입을 반환한다.

        Args:
            type_id: 타입 UUID
        Returns:
            타입 딕셔너리 또는 None
        """

    @abstractmethod
    def delete_report_type(self, type_id: str):
        """보고서 타입을 삭제한다.

        Args:
            type_id: 타입 UUID
        """

    @abstractmethod
    def find_type_by_hash(self, req_hash: str) -> dict | None:
        """req_hash가 일치하는 보고서 타입을 반환한다.

        Args:
            req_hash: 요구사항 필드명 해시 (8자리)
        Returns:
            타입 딕셔너리 또는 None
        """

    @abstractmethod
    def create_report_type_with_hash(
        self, name: str, content: str, requirements: list, req_hash: str
    ) -> str:
        """신규 보고서 타입을 생성하고 ID를 반환한다.

        Args:
            name: 타입명 (첫 파일명)
            content: 첫 파일 내용
            requirements: 필드명만 포함한 요구사항 리스트 (그룹화용)
            req_hash: 요구사항 해시
        Returns:
            생성된 타입 ID
        """

    @abstractmethod
    def add_type_file(
        self, type_id: str, filename: str, content: str, requirements: list
    ) -> dict:
        """보고서 타입에 파일을 추가하고 파일 레코드를 반환한다.

        Args:
            type_id: 보고서 타입 UUID
            filename: 파일명
            content: 파일 내용
            requirements: 파일별 요구사항(값 포함) 리스트
        Returns:
            생성된 파일 레코드 딕셔너리
        """

    @abstractmethod
    def get_type_files(self, type_id: str) -> list:
        """보고서 타입에 속한 파일 목록을 반환한다.

        Args:
            type_id: 보고서 타입 UUID
        Returns:
            파일 레코드 딕셔너리 리스트 (requirements 포함)
        """

    @abstractmethod
    def get_type_file(self, file_id: str) -> dict | None:
        """특정 파일 레코드를 반환한다.

        Args:
            file_id: 파일 UUID
        Returns:
            파일 레코드 딕셔너리 또는 None
        """

    @abstractmethod
    def update_report_type_name(self, type_id: str, name: str) -> bool:
        """보고서 타입명을 수정한다.

        Args:
            type_id: 보고서 타입 UUID
            name: 새 타입명
        Returns:
            수정 성공 여부
        """

    @abstractmethod
    def get_type_name_exists(self, name: str, exclude_id: str = "") -> bool:
        """동일한 보고서 타입명이 존재하는지 확인한다."""

    @abstractmethod
    def create_report_type_with_template(
        self, name: str, file_bytes: bytes, file_mime: str,
        filename: str, analysis: dict
    ) -> tuple:
        """신규 보고서 타입과 형식 파일을 생성하고 (type_id, template_id)를 반환한다."""

    @abstractmethod
    def get_template_by_type(self, type_id: str) -> dict | None:
        """보고서 타입의 형식 파일 정보를 반환한다."""

    @abstractmethod
    def get_template_bytes(self, type_id: str) -> dict | None:
        """형식 파일 다운로드용 바이트와 메타 정보를 반환한다."""

    @abstractmethod
    def create_completed_report(
        self, type_id: str, filename: str, file_bytes: bytes,
        file_mime: str, analysis: dict, is_mismatched: bool
    ) -> dict:
        """완료 보고서를 저장하고 레코드를 반환한다."""

    @abstractmethod
    def get_completed_reports(self, type_id: str) -> list:
        """보고서 타입의 완료 보고서 목록을 최신순으로 반환한다."""

    @abstractmethod
    def get_completed_report_bytes(self, report_id: str) -> dict | None:
        """완료 보고서 다운로드용 바이트와 메타 정보를 반환한다."""

    @abstractmethod
    def delete_completed_report(self, report_id: str) -> bool:
        """완료 보고서를 삭제한다."""

    @abstractmethod
    def get_completed_analyses(self, type_id: str) -> list:
        """종합 분석용 완료 보고서 분석 결과 목록을 반환한다."""

    @abstractmethod
    def create_synthesis(self, type_id: str, content: dict, replace: bool = False) -> dict:
        """종합 분석 결과를 저장하고 반환한다. replace=True이면 기존 히스토리를 모두 대체한다."""

    @abstractmethod
    def get_synthesis_history(self, type_id: str) -> list:
        """종합 분석 히스토리를 최신순으로 반환한다."""

    # ── generated_reports ──

    @abstractmethod
    def create_generated_report(
        self, incident_id: str, type_id: str, type_name: str, content: str,
        file_bytes: bytes | None = None, file_mime: str = "",
        file_ext: str = ".txt", ai_provider: str = "",
    ) -> dict:
        """생성된 보고서를 저장하고 반환한다.

        Args:
            incident_id: 장애 이력 UUID
            type_id: 보고서 타입 UUID
            type_name: 보고서 타입명 스냅샷
            content: 보고서 전문 텍스트
            file_bytes: 생성된 파일 바이너리 (다운로드용)
            file_mime: 파일 MIME 타입
            file_ext: 파일 확장자
            ai_provider: 생성에 사용한 AI 제공사
        Returns:
            저장된 보고서 딕셔너리
        """

    @abstractmethod
    def get_generated_report_bytes(self, gen_id: str) -> dict | None:
        """생성된 보고서의 파일 바이트와 메타 정보를 반환한다 (다운로드용).

        Args:
            gen_id: 생성된 보고서 UUID
        Returns:
            {file_bytes, file_mime, file_ext, report_type_name} 딕셔너리 또는 None
        """

    @abstractmethod
    def get_generated_reports(self, incident_id: str) -> list:
        """특정 장애 이력의 생성된 보고서 목록을 반환한다.

        Args:
            incident_id: 장애 이력 UUID
        Returns:
            보고서 딕셔너리 리스트
        """

    @abstractmethod
    def get_generated_report(self, incident_id: str, gen_id: str) -> dict | None:
        """생성된 특정 보고서를 반환한다.

        Args:
            incident_id: 장애 이력 UUID
            gen_id: 생성된 보고서 UUID
        Returns:
            보고서 딕셔너리 또는 None
        """

    @abstractmethod
    def delete_generated_report(self, gen_id: str):
        """생성된 보고서를 삭제한다.

        Args:
            gen_id: 생성된 보고서 UUID
        """

    # ── improvements ──

    @abstractmethod
    def create_improvement(self, incident_id: str, data: dict) -> dict:
        """개선방안을 등록하고 생성된 항목을 반환한다.

        Args:
            incident_id: 인시던트 ID
            data: title, description, assignee, due_date, status
        Returns:
            생성된 개선방안 딕셔너리
        """

    @abstractmethod
    def get_improvement(self, item_id: str) -> dict | None:
        """특정 개선방안 항목을 반환한다.

        Args:
            item_id: 개선방안 ID
        Returns:
            개선방안 딕셔너리 또는 None
        """

    @abstractmethod
    def get_improvements(self, incident_id: str) -> list:
        """인시던트의 개선방안 목록을 반환한다.

        Args:
            incident_id: 인시던트 ID
        Returns:
            개선방안 딕셔너리 리스트
        """

    @abstractmethod
    def update_improvement(self, item_id: str, data: dict) -> dict | None:
        """개선방안을 수정하고 수정된 항목을 반환한다.

        Args:
            item_id: 개선방안 ID
            data: 수정할 필드 딕셔너리
        Returns:
            수정된 개선방안 딕셔너리 또는 None
        """

    @abstractmethod
    def delete_improvement(self, item_id: str) -> bool:
        """개선방안을 삭제한다.

        Args:
            item_id: 개선방안 ID
        Returns:
            삭제 성공 여부
        """
