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

    # ── generated_reports ──

    @abstractmethod
    def create_generated_report(
        self, incident_id: str, type_id: str, type_name: str, content: str
    ) -> dict:
        """생성된 보고서를 저장하고 반환한다.

        Args:
            incident_id: 장애 이력 UUID
            type_id: 보고서 타입 UUID
            type_name: 보고서 타입명 스냅샷
            content: 보고서 전문
        Returns:
            저장된 보고서 딕셔너리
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

    # ── report_types_new (보고서 양식 관리 신규 구현) ──

    @abstractmethod
    def create_report_type_new(
        self, name: str, filename: str, file_bytes: bytes, file_mime: str,
        purpose: str, requirements: list, notes: str, audience: str = "general",
    ) -> dict:
        """보고서 양식(타입)을 등록하고 생성된 항목을 반환한다.

        Args:
            name: 보고서 타입명
            filename: 양식 원본 파일명
            file_bytes: 양식 원본 파일 바이트
            file_mime: 양식 파일 MIME 타입
            purpose: AI가 분석한 보고서 목적
            requirements: AI가 추출한 항목 목록
            notes: AI가 분석한 특이사항
            audience: 독자 대상 ("general" 실무자/일반, "executive" 비IT 임원·경영진)
        Returns:
            생성된 타입 딕셔너리 (파일 바이트 제외)
        """

    @abstractmethod
    def get_report_type_name_exists_new(self, name: str, exclude_id: str = "") -> bool:
        """보고서 타입명이 이미 존재하는지 확인한다.

        Args:
            name: 확인할 타입명
            exclude_id: 검사에서 제외할 타입 UUID (수정 시 자기 자신 제외)
        Returns:
            존재 여부
        """

    @abstractmethod
    def get_report_types_new(self) -> list:
        """등록된 보고서 양식 목록을 최신순으로 반환한다 (파일 바이트 제외).

        Returns:
            타입 딕셔너리 리스트
        """

    @abstractmethod
    def get_report_type_new(self, type_id: str) -> dict | None:
        """특정 보고서 양식을 반환한다 (파일 바이트 제외).

        Args:
            type_id: 타입 UUID
        Returns:
            타입 딕셔너리 또는 None
        """

    @abstractmethod
    def get_report_type_template_bytes_new(self, type_id: str) -> dict | None:
        """보고서 양식의 원본 파일 바이트를 반환한다 (다운로드 전용).

        Args:
            type_id: 타입 UUID
        Returns:
            {"filename", "file_bytes", "file_mime"} 딕셔너리 또는 None
        """

    @abstractmethod
    def update_report_type_name_new(self, type_id: str, name: str) -> dict | None:
        """보고서 양식의 타입명을 수정한다.

        Args:
            type_id: 타입 UUID
            name: 새 타입명
        Returns:
            수정된 타입 딕셔너리 또는 None
        """

    @abstractmethod
    def delete_report_type_new(self, type_id: str):
        """보고서 양식과 연관된 완료 보고서·종합 분석 이력을 모두 삭제한다.

        Args:
            type_id: 타입 UUID
        """

    # ── completed_reports_new ──

    @abstractmethod
    def create_completed_report_new(
        self, type_id: str, filename: str, file_bytes: bytes, file_mime: str,
        analysis: dict, is_mismatched: bool, mismatch_reason: str,
    ) -> dict:
        """완료 보고서를 등록하고 생성된 항목을 반환한다.

        Args:
            type_id: 보고서 타입 UUID
            filename: 완료 보고서 파일명
            file_bytes: 완료 보고서 파일 바이트
            file_mime: 완료 보고서 MIME 타입
            analysis: AI 분석 결과 딕셔너리
            is_mismatched: 양식과 타입 불일치 여부
            mismatch_reason: 불일치 사유
        Returns:
            생성된 완료 보고서 딕셔너리 (파일 바이트 제외)
        """

    @abstractmethod
    def get_completed_reports_new(self, type_id: str) -> list:
        """보고서 타입의 완료 보고서 목록을 등록순으로 반환한다 (파일 바이트 제외).

        Args:
            type_id: 타입 UUID
        Returns:
            완료 보고서 딕셔너리 리스트
        """

    @abstractmethod
    def get_completed_report_new(self, report_id: str) -> dict | None:
        """특정 완료 보고서를 반환한다 (파일 바이트 제외).

        Args:
            report_id: 완료 보고서 UUID
        Returns:
            완료 보고서 딕셔너리 또는 None
        """

    @abstractmethod
    def get_completed_report_bytes_new(self, report_id: str) -> dict | None:
        """완료 보고서의 원본 파일 바이트를 반환한다 (다운로드 전용).

        Args:
            report_id: 완료 보고서 UUID
        Returns:
            {"filename", "file_bytes", "file_mime"} 딕셔너리 또는 None
        """

    @abstractmethod
    def delete_completed_report_new(self, report_id: str) -> bool:
        """완료 보고서를 삭제한다.

        Args:
            report_id: 완료 보고서 UUID
        Returns:
            삭제 성공 여부
        """

    @abstractmethod
    def get_non_mismatched_completed_reports_new_asc(self, type_id: str) -> list:
        """양식과 일치하는 완료 보고서 목록을 등록순으로 반환한다 (종합 분석 대상).

        Args:
            type_id: 타입 UUID
        Returns:
            완료 보고서 딕셔너리 리스트 (파일 바이트 제외)
        """

    @abstractmethod
    def mark_completed_report_new_synthesized(self, report_id: str):
        """완료 보고서를 종합 분석 반영 완료 상태로 표시한다.

        Args:
            report_id: 완료 보고서 UUID
        """

    # ── synthesis_history_new ──

    @abstractmethod
    def create_synthesis_new(self, type_id: str, content: dict, based_on_count: int) -> dict:
        """종합 분석 결과를 이력에 누적 저장한다.

        Args:
            type_id: 타입 UUID
            content: 종합 분석 결과 딕셔너리
            based_on_count: 이 종합 분석이 반영한 누적 완료 보고서 건수
        Returns:
            생성된 종합 분석 딕셔너리
        """

    @abstractmethod
    def get_synthesis_history_new(self, type_id: str) -> list:
        """보고서 타입의 종합 분석 이력을 최신순으로 반환한다.

        Args:
            type_id: 타입 UUID
        Returns:
            종합 분석 딕셔너리 리스트
        """

    @abstractmethod
    def get_latest_synthesis_new(self, type_id: str) -> dict | None:
        """보고서 타입의 최신 종합 분석 결과를 반환한다.

        Args:
            type_id: 타입 UUID
        Returns:
            종합 분석 딕셔너리 또는 None
        """

    @abstractmethod
    def delete_synthesis_new(self, type_id: str):
        """보고서 타입의 종합 분석 이력을 모두 삭제하고 완료 보고서의 반영 상태를 되돌린다.

        Args:
            type_id: 타입 UUID
        """
