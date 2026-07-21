from __future__ import annotations
import json
import sqlite3
import uuid
from datetime import datetime

from db.base import BaseDBRepo

DB_PATH = "incident_autopsy.db"

# update 허용 컬럼 화이트리스트 — 동적 SQL 컬럼명 삽입을 안전하게 제한한다
_INCIDENT_UPDATE_COLS = frozenset({
    "status", "analysis_result", "report_content",
    "resolution", "rag_context",
    "resolver_role", "resolved_at", "guide_url",
})
_IMPROVEMENT_UPDATE_COLS = frozenset({"title", "description", "assignee", "due_date", "status"})


class SQLiteRepo(BaseDBRepo):
    """SQLite를 사용하는 DB 레포지토리 구현체"""

    def init_db(self):
        """데이터베이스 및 테이블을 초기화하고 RAG 컬럼 마이그레이션을 수행한다."""
        with self._connect() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS incident_reports (
                    id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    log_filename TEXT NOT NULL,
                    ai_provider TEXT NOT NULL,
                    status TEXT NOT NULL,
                    analysis_result TEXT,
                    report_content TEXT
                );

                CREATE TABLE IF NOT EXISTS api_settings (
                    provider TEXT PRIMARY KEY,
                    api_key TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS report_types (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    template_content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS generated_reports (
                    id TEXT PRIMARY KEY,
                    incident_id TEXT NOT NULL,
                    report_type_id TEXT,
                    report_type_name TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS improvements (
                    id TEXT PRIMARY KEY,
                    incident_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    description TEXT DEFAULT '',
                    assignee TEXT DEFAULT '',
                    due_date TEXT DEFAULT '',
                    status TEXT DEFAULT 'open',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS report_type_templates (
                    id TEXT PRIMARY KEY,
                    type_id TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    file_bytes BLOB NOT NULL,
                    file_mime TEXT NOT NULL,
                    analysis TEXT NOT NULL DEFAULT '{}',
                    uploaded_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS completed_reports (
                    id TEXT PRIMARY KEY,
                    type_id TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    file_bytes BLOB NOT NULL,
                    file_mime TEXT NOT NULL,
                    analysis TEXT NOT NULL DEFAULT '{}',
                    is_mismatched INTEGER NOT NULL DEFAULT 0,
                    is_synthesized INTEGER NOT NULL DEFAULT 0,
                    uploaded_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS synthesis_history (
                    id TEXT PRIMARY KEY,
                    type_id TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS grafana_dashboards (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    url TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS report_types_new (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    template_filename TEXT NOT NULL,
                    template_file_bytes BLOB NOT NULL,
                    template_file_mime TEXT NOT NULL,
                    purpose TEXT DEFAULT '',
                    requirements TEXT NOT NULL DEFAULT '[]',
                    notes TEXT DEFAULT '',
                    audience TEXT NOT NULL DEFAULT 'general',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS completed_reports_new (
                    id TEXT PRIMARY KEY,
                    type_id TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    file_bytes BLOB NOT NULL,
                    file_mime TEXT NOT NULL,
                    is_mismatched INTEGER NOT NULL DEFAULT 0,
                    mismatch_reason TEXT DEFAULT '',
                    is_synthesized INTEGER NOT NULL DEFAULT 0,
                    analysis TEXT NOT NULL DEFAULT '{}',
                    uploaded_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS synthesis_history_new (
                    id TEXT PRIMARY KEY,
                    type_id TEXT NOT NULL,
                    based_on_count INTEGER NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
            """)
            # 기존 DB 마이그레이션 — 컬럼이 이미 존재하면 무시
            for col in ("resolution", "rag_context", "resolver_role", "resolved_at", "guide_url", "server_metrics"):
                try:
                    conn.execute(
                        f"ALTER TABLE incident_reports ADD COLUMN {col} TEXT DEFAULT NULL"
                    )
                except Exception:
                    pass
            try:
                conn.execute("ALTER TABLE report_types ADD COLUMN template_id TEXT DEFAULT ''")
            except Exception:
                pass
            try:
                conn.execute("ALTER TABLE generated_reports ADD COLUMN display_name TEXT DEFAULT ''")
            except Exception:
                pass
            try:
                conn.execute("ALTER TABLE generated_reports ADD COLUMN file_bytes BLOB DEFAULT NULL")
            except Exception:
                pass
            try:
                conn.execute("ALTER TABLE generated_reports ADD COLUMN file_mime TEXT DEFAULT ''")
            except Exception:
                pass
            # elapsed_seconds 마이그레이션
            for tbl in ("incident_reports", "completed_reports", "synthesis_history", "generated_reports"):
                try:
                    conn.execute(f"ALTER TABLE {tbl} ADD COLUMN elapsed_seconds REAL DEFAULT NULL")
                except Exception:
                    pass
            try:
                conn.execute("ALTER TABLE report_types_new ADD COLUMN audience TEXT DEFAULT 'general'")
            except Exception:
                pass

    def _connect(self) -> sqlite3.Connection:
        """SQLite 연결을 반환한다."""
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        return conn

    @staticmethod
    def _now() -> str:
        """현재 시각을 ISO 형식 문자열로 반환한다."""
        return datetime.now().isoformat()

    # ── incident_reports ──

    def create_incident(self, data: dict) -> str:
        """장애 분석 이력을 생성하고 생성된 ID를 반환한다.

        Args:
            data: log_filename, ai_provider, status, analysis_result, report_content
        Returns:
            생성된 이력 ID
        """
        incident_id = data.get("id") or str(uuid.uuid4())
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO incident_reports
                   (id, created_at, log_filename, ai_provider, status,
                    analysis_result, report_content, rag_context, elapsed_seconds, server_metrics)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    incident_id,
                    self._now(),
                    data["log_filename"],
                    data["ai_provider"],
                    data["status"],
                    json.dumps(data.get("analysis_result"), ensure_ascii=False),
                    data.get("report_content"),
                    data.get("rag_context"),
                    data.get("elapsed_seconds"),
                    data.get("server_metrics"),
                ),
            )
        return incident_id

    def get_incidents(self) -> list:
        """장애 분석 이력 목록을 최신순으로 반환한다 (보고서 건수 포함).

        Returns:
            이력 딕셔너리 리스트
        """
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT r.*,
                          COUNT(g.id) AS generated_report_count
                   FROM incident_reports r
                   LEFT JOIN generated_reports g ON g.incident_id = r.id
                   GROUP BY r.id
                   ORDER BY r.created_at DESC"""
            ).fetchall()
        return [dict(row) for row in rows]

    def get_incident(self, incident_id: str) -> dict | None:
        """특정 장애 분석 이력을 반환한다.

        Args:
            incident_id: 이력 UUID
        Returns:
            이력 딕셔너리 또는 None
        """
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM incident_reports WHERE id = ?", (incident_id,)
            ).fetchone()
        return dict(row) if row else None

    def delete_incident(self, incident_id: str):
        """장애 분석 이력과 연관된 생성 보고서를 모두 삭제한다.

        Args:
            incident_id: 이력 UUID
        """
        with self._connect() as conn:
            conn.execute("DELETE FROM generated_reports WHERE incident_id = ?", (incident_id,))
            conn.execute("DELETE FROM incident_reports WHERE id = ?", (incident_id,))

    def update_incident(self, incident_id: str, data: dict):
        """장애 분석 이력을 수정한다.

        Args:
            incident_id: 이력 UUID
            data: 수정할 필드 딕셔너리 (허용 컬럼: status, analysis_result, report_content)
        """
        filtered = {k: v for k, v in data.items() if k in _INCIDENT_UPDATE_COLS}
        if not filtered:
            return
        fields = ", ".join(f"{k} = ?" for k in filtered)
        values = list(filtered.values()) + [incident_id]
        with self._connect() as conn:
            conn.execute(
                f"UPDATE incident_reports SET {fields} WHERE id = ?", values
            )

    # ── api_settings ──

    def get_api_key(self, provider: str) -> str | None:
        """특정 AI 제공사의 API 키를 반환한다.

        Args:
            provider: AI 제공사 식별자
        Returns:
            API 키 문자열 또는 None
        """
        with self._connect() as conn:
            row = conn.execute(
                "SELECT api_key FROM api_settings WHERE provider = ?", (provider,)
            ).fetchone()
        return row["api_key"] if row else None

    def get_all_api_keys(self) -> dict:
        """저장된 모든 AI API 키를 반환한다 (마스킹 없음).

        Returns:
            제공사별 API 키 딕셔너리
        """
        with self._connect() as conn:
            rows = conn.execute("SELECT provider, api_key FROM api_settings").fetchall()
        return {row["provider"]: row["api_key"] for row in rows}

    def save_api_keys(self, settings: dict):
        """AI API 키를 저장한다. 빈 값이면 해당 키를 삭제한다.

        Args:
            settings: 제공사별 API 키 딕셔너리
        """
        with self._connect() as conn:
            for provider, api_key in settings.items():
                if api_key:
                    conn.execute(
                        """INSERT INTO api_settings (provider, api_key, updated_at)
                           VALUES (?, ?, ?)
                           ON CONFLICT(provider) DO UPDATE SET api_key=?, updated_at=?""",
                        (provider, api_key, self._now(), api_key, self._now()),
                    )
                else:
                    conn.execute(
                        "DELETE FROM api_settings WHERE provider = ?", (provider,)
                    )

    # ── report_types ──

    def create_report_type(self, name: str, content: str) -> str:
        """보고서 타입을 등록하고 생성된 ID를 반환한다.

        Args:
            name: 파일명 (타입명)
            content: 파일 내용 (템플릿)
        Returns:
            생성된 타입 ID
        """
        type_id = str(uuid.uuid4())
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO report_types (id, name, template_content, created_at) VALUES (?, ?, ?, ?)",
                (type_id, name, content, self._now()),
            )
        return type_id

    def get_report_types(self) -> list:
        """등록된 보고서 타입 목록을 최신순으로 반환한다.

        Returns:
            타입 딕셔너리 리스트
        """
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, name, created_at FROM report_types ORDER BY created_at DESC"
            ).fetchall()
        return [dict(row) for row in rows]

    def get_report_type(self, type_id: str) -> dict | None:
        """특정 보고서 타입을 반환한다 (template_content 포함).

        Args:
            type_id: 타입 UUID
        Returns:
            타입 딕셔너리 또는 None
        """
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM report_types WHERE id = ?", (type_id,)
            ).fetchone()
        return dict(row) if row else None

    def delete_report_type(self, type_id: str):
        """보고서 타입과 연결된 모든 데이터를 삭제한다.

        Args:
            type_id: 타입 UUID
        """
        with self._connect() as conn:
            conn.execute("DELETE FROM report_type_templates WHERE type_id = ?", (type_id,))
            conn.execute("DELETE FROM completed_reports WHERE type_id = ?", (type_id,))
            conn.execute("DELETE FROM synthesis_history WHERE type_id = ?", (type_id,))
            conn.execute("DELETE FROM report_types WHERE id = ?", (type_id,))

    def get_type_name_exists(self, name: str, exclude_id: str = "") -> bool:
        """동일한 보고서 타입명이 존재하는지 확인한다.

        Args:
            name: 확인할 타입명
            exclude_id: 제외할 타입 UUID (수정 시 자기 자신 제외)
        Returns:
            중복 존재 여부
        """
        with self._connect() as conn:
            if exclude_id:
                row = conn.execute(
                    "SELECT id FROM report_types WHERE name = ? AND id != ?", (name, exclude_id)
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT id FROM report_types WHERE name = ?", (name,)
                ).fetchone()
        return row is not None

    def update_report_type_name(self, type_id: str, name: str) -> bool:
        """보고서 타입명을 수정한다.

        Args:
            type_id: 보고서 타입 UUID
            name: 새 타입명
        Returns:
            수정 성공 여부
        """
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE report_types SET name = ? WHERE id = ?", (name, type_id)
            )
        return cursor.rowcount > 0

    # ── report_type_templates ──

    def create_report_type_with_template(
        self, name: str, file_bytes: bytes, file_mime: str,
        filename: str, analysis: dict
    ) -> tuple[str, str]:
        """신규 보고서 타입과 형식 파일을 생성하고 (type_id, template_id)를 반환한다.

        Args:
            name: 보고서 타입명
            file_bytes: 원본 파일 바이트
            file_mime: MIME 타입
            filename: 파일명
            analysis: AI 분석 결과 딕셔너리
        Returns:
            (type_id, template_id) 튜플
        """
        type_id = str(uuid.uuid4())
        template_id = str(uuid.uuid4())
        now = self._now()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO report_types (id, name, template_content, created_at, template_id) VALUES (?, ?, ?, ?, ?)",
                (type_id, name, "", now, template_id),
            )
            conn.execute(
                """INSERT INTO report_type_templates (id, type_id, filename, file_bytes, file_mime, analysis, uploaded_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (template_id, type_id, filename, file_bytes,
                 file_mime, json.dumps(analysis, ensure_ascii=False), now),
            )
        return type_id, template_id

    def get_template_by_type(self, type_id: str) -> dict | None:
        """보고서 타입의 형식 파일 정보를 반환한다 (file_bytes 제외).

        Args:
            type_id: 보고서 타입 UUID
        Returns:
            형식 파일 딕셔너리 또는 None
        """
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, type_id, filename, file_mime, analysis, uploaded_at FROM report_type_templates WHERE type_id = ?",
                (type_id,)
            ).fetchone()
        if not row:
            return None
        d = dict(row)
        try:
            d["analysis"] = json.loads(d["analysis"])
        except Exception:
            d["analysis"] = {}
        return d

    def get_template_bytes(self, type_id: str) -> dict | None:
        """형식 파일의 바이트와 메타 정보를 반환한다 (다운로드용).

        Args:
            type_id: 보고서 타입 UUID
        Returns:
            {"file_bytes", "filename", "file_mime"} 또는 None
        """
        with self._connect() as conn:
            row = conn.execute(
                "SELECT filename, file_bytes, file_mime FROM report_type_templates WHERE type_id = ?",
                (type_id,),
            ).fetchone()
        return dict(row) if row else None

    # ── completed_reports ──

    def create_completed_report(
        self, type_id: str, filename: str, file_bytes: bytes,
        file_mime: str, analysis: dict, is_mismatched: bool,
        elapsed_seconds: float | None = None,
    ) -> dict:
        """완료 보고서를 저장하고 레코드를 반환한다 (file_bytes 제외).

        Args:
            type_id: 보고서 타입 UUID
            filename: 파일명
            file_bytes: 원본 파일 바이트
            file_mime: MIME 타입
            analysis: AI 분析 결과 딕셔너리
            is_mismatched: 타입 불일치 여부
            elapsed_seconds: AI 분석 소요 시간(초)
        Returns:
            생성된 레코드 딕셔너리
        """
        report_id = str(uuid.uuid4())
        uploaded_at = self._now()
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO completed_reports
                   (id, type_id, filename, file_bytes, file_mime, analysis, is_mismatched, uploaded_at, elapsed_seconds)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (report_id, type_id, filename, file_bytes, file_mime,
                 json.dumps(analysis, ensure_ascii=False),
                 1 if is_mismatched else 0, uploaded_at, elapsed_seconds),
            )
        return {
            "id": report_id,
            "type_id": type_id,
            "filename": filename,
            "file_mime": file_mime,
            "analysis": analysis,
            "is_mismatched": is_mismatched,
            "is_synthesized": False,
            "uploaded_at": uploaded_at,
            "elapsed_seconds": elapsed_seconds,
        }

    def get_completed_reports(self, type_id: str) -> list:
        """보고서 타입의 완료 보고서 목록을 최신순으로 반환한다 (file_bytes 제외).

        Args:
            type_id: 보고서 타입 UUID
        Returns:
            완료 보고서 딕셔너리 리스트
        """
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT id, type_id, filename, file_mime, analysis, is_mismatched, is_synthesized, uploaded_at, elapsed_seconds
                   FROM completed_reports WHERE type_id = ?
                   ORDER BY uploaded_at DESC""",
                (type_id,),
            ).fetchall()
        result = []
        for row in rows:
            d = dict(row)
            try:
                d["analysis"] = json.loads(d["analysis"])
            except Exception:
                d["analysis"] = {}
            d["is_mismatched"] = bool(d["is_mismatched"])
            d["is_synthesized"] = bool(d.get("is_synthesized", 0))
            result.append(d)
        return result

    def get_completed_report(self, report_id: str) -> dict | None:
        """완료 보고서 단건을 반환한다 (file_bytes 제외).

        Args:
            report_id: 완료 보고서 UUID
        Returns:
            완료 보고서 딕셔너리 또는 None
        """
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, type_id, filename, file_mime, analysis, is_mismatched, is_synthesized, uploaded_at, elapsed_seconds FROM completed_reports WHERE id = ?",
                (report_id,),
            ).fetchone()
        if not row:
            return None
        d = dict(row)
        try:
            d["analysis"] = json.loads(d["analysis"])
        except Exception:
            d["analysis"] = {}
        d["is_mismatched"] = bool(d["is_mismatched"])
        d["is_synthesized"] = bool(d.get("is_synthesized", 0))
        return d

    def get_completed_report_bytes(self, report_id: str) -> dict | None:
        """완료 보고서의 파일 바이트와 메타 정보를 반환한다 (다운로드용).

        Args:
            report_id: 완료 보고서 UUID
        Returns:
            {"file_bytes", "filename", "file_mime"} 또는 None
        """
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, filename, file_bytes, file_mime FROM completed_reports WHERE id = ?",
                (report_id,),
            ).fetchone()
        return dict(row) if row else None

    def delete_completed_report(self, report_id: str) -> bool:
        """완료 보고서를 삭제한다.

        Args:
            report_id: 완료 보고서 UUID
        Returns:
            삭제 성공 여부
        """
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM completed_reports WHERE id = ?", (report_id,))
        return cursor.rowcount > 0

    def get_non_mismatched_completed_reports_asc(self, type_id: str) -> list:
        """불일치 제외 완료 보고서를 등록 순(오래된 순)으로 반환한다 (종합 분석 순서 검증용).

        Args:
            type_id: 보고서 타입 UUID
        Returns:
            {"id", "filename", "is_synthesized", "uploaded_at"} 리스트
        """
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT id, filename, is_synthesized, uploaded_at
                   FROM completed_reports
                   WHERE type_id = ? AND (is_mismatched IS NULL OR is_mismatched = 0)
                   ORDER BY uploaded_at ASC""",
                (type_id,),
            ).fetchall()
        return [
            {**dict(row), "is_synthesized": bool(row["is_synthesized"])}
            for row in rows
        ]

    def mark_completed_report_synthesized(self, report_id: str) -> None:
        """완료 보고서를 종합 분석 반영 완료 상태로 표시한다.

        Args:
            report_id: 완료 보고서 UUID
        """
        with self._connect() as conn:
            conn.execute(
                "UPDATE completed_reports SET is_synthesized = 1 WHERE id = ?",
                (report_id,),
            )

    # ── synthesis_history ──

    def create_synthesis(self, type_id: str, content: dict, replace: bool = False, elapsed_seconds: float | None = None) -> dict:
        """종합 분석 결과를 저장하고 반환한다.

        Args:
            type_id: 보고서 타입 UUID
            content: 종합 분析 딕셔너리
            replace: True이면 기존 히스토리를 모두 삭제 후 저장 (재시도 시 사용)
            elapsed_seconds: AI 분析 소요 시간(초)
        Returns:
            생성된 히스토리 레코드 딕셔너리
        """
        hist_id = str(uuid.uuid4())
        created_at = self._now()
        with self._connect() as conn:
            if replace:
                conn.execute("DELETE FROM synthesis_history WHERE type_id = ?", (type_id,))
            conn.execute(
                "INSERT INTO synthesis_history (id, type_id, content, created_at, elapsed_seconds) VALUES (?, ?, ?, ?, ?)",
                (hist_id, type_id, json.dumps(content, ensure_ascii=False), created_at, elapsed_seconds),
            )
        return {"id": hist_id, "type_id": type_id, "content": content, "created_at": created_at, "elapsed_seconds": elapsed_seconds}

    def get_synthesis_history(self, type_id: str) -> list:
        """보고서 타입의 종합 분석 히스토리를 최신순으로 반환한다.

        Args:
            type_id: 보고서 타입 UUID
        Returns:
            히스토리 딕셔너리 리스트
        """
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, type_id, content, created_at, elapsed_seconds FROM synthesis_history WHERE type_id = ? ORDER BY created_at DESC",
                (type_id,),
            ).fetchall()
        result = []
        for row in rows:
            d = dict(row)
            try:
                d["content"] = json.loads(d["content"])
            except Exception:
                d["content"] = {}
            result.append(d)
        return result

    def delete_synthesis(self, type_id: str) -> None:
        """보고서 타입의 종합 분석 히스토리를 모두 삭제한다.

        Args:
            type_id: 보고서 타입 UUID
        """
        with self._connect() as conn:
            conn.execute("DELETE FROM synthesis_history WHERE type_id = ?", (type_id,))
            conn.execute("UPDATE completed_reports SET is_synthesized = 0 WHERE type_id = ?", (type_id,))

    # ── generated_reports ──

    def create_generated_report(
        self, incident_id: str, type_id: str, type_name: str, content: str,
        display_name: str = "", file_bytes: bytes | None = None, file_mime: str = "",
        elapsed_seconds: float | None = None,
    ) -> dict:
        """생성된 보고서를 저장하고 반환한다.

        Args:
            incident_id: 장애 이력 UUID
            type_id: 보고서 타입 UUID
            type_name: 보고서 타입명 스냅샷
            content: 보고서 전문 텍스트
            display_name: 목록에 표시할 파일명 (없으면 type_name 사용)
            file_bytes: 실제 파일 바이트 (docx, 없으면 None)
            file_mime: 파일 MIME 타입
            elapsed_seconds: AI 보고서 생성 소요 시간(초)
        Returns:
            저장된 보고서 딕셔너리
        """
        gen_id = str(uuid.uuid4())
        created_at = self._now()
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO generated_reports
                   (id, incident_id, report_type_id, report_type_name, content, created_at, display_name, file_bytes, file_mime, elapsed_seconds)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (gen_id, incident_id, type_id, type_name, content, created_at, display_name, file_bytes, file_mime, elapsed_seconds),
            )
        return {
            "id": gen_id,
            "incident_id": incident_id,
            "report_type_id": type_id,
            "report_type_name": type_name,
            "display_name": display_name,
            "created_at": created_at,
            "elapsed_seconds": elapsed_seconds,
        }

    def get_generated_reports(self, incident_id: str) -> list:
        """특정 장애 이력의 생성된 보고서 목록을 반환한다.

        Args:
            incident_id: 장애 이력 UUID
        Returns:
            보고서 딕셔너리 리스트 (content 제외)
        """
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT id, incident_id, report_type_id, report_type_name, display_name, created_at, elapsed_seconds
                   FROM generated_reports WHERE incident_id = ?
                   ORDER BY created_at DESC""",
                (incident_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_generated_report(self, incident_id: str, gen_id: str) -> dict | None:
        """생성된 특정 보고서를 반환한다 (content 포함).

        Args:
            incident_id: 장애 이력 UUID
            gen_id: 생성된 보고서 UUID
        Returns:
            보고서 딕셔너리 또는 None
        """
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM generated_reports WHERE id = ? AND incident_id = ?",
                (gen_id, incident_id),
            ).fetchone()
        return dict(row) if row else None

    def delete_generated_report(self, gen_id: str):
        """생성된 보고서를 삭제한다.

        Args:
            gen_id: 생성된 보고서 UUID
        """
        with self._connect() as conn:
            conn.execute("DELETE FROM generated_reports WHERE id = ?", (gen_id,))

    # ── improvements ──

    def create_improvement(self, incident_id: str, data: dict) -> dict:
        """개선방안을 등록하고 생성된 항목을 반환한다.

        Args:
            incident_id: 인시던트 ID
            data: title, description, assignee, due_date, status
        Returns:
            생성된 개선방안 딕셔너리
        """
        item_id = str(uuid.uuid4())
        created_at = self._now()
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO improvements
                   (id, incident_id, title, description, assignee, due_date, status, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (item_id, incident_id, data["title"], data.get("description", ""),
                 data.get("assignee", ""), data.get("due_date", ""),
                 data.get("status", "open"), created_at),
            )
        return {"id": item_id, "incident_id": incident_id, "created_at": created_at, **data}

    def get_improvements(self, incident_id: str) -> list:
        """인시던트의 개선방안 목록을 반환한다.

        Args:
            incident_id: 인시던트 ID
        Returns:
            개선방안 딕셔너리 리스트
        """
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM improvements WHERE incident_id = ? ORDER BY created_at ASC",
                (incident_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def update_improvement(self, item_id: str, data: dict) -> dict | None:
        """개선방안을 수정하고 수정된 항목을 반환한다.

        Args:
            item_id: 개선방안 ID
            data: 수정할 필드 딕셔너리 (허용 컬럼: title, description, assignee, due_date, status)
        Returns:
            수정된 개선방안 딕셔너리 또는 None
        """
        filtered = {k: v for k, v in data.items() if k in _IMPROVEMENT_UPDATE_COLS}
        if not filtered:
            return None
        fields = ", ".join(f"{k} = ?" for k in filtered)
        values = list(filtered.values()) + [item_id]
        with self._connect() as conn:
            conn.execute(f"UPDATE improvements SET {fields} WHERE id = ?", values)
            row = conn.execute("SELECT * FROM improvements WHERE id = ?", (item_id,)).fetchone()
        return dict(row) if row else None

    def get_improvement(self, item_id: str) -> dict | None:
        """특정 개선방안 항목을 반환한다.

        Args:
            item_id: 개선방안 ID
        Returns:
            개선방안 딕셔너리 또는 None
        """
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM improvements WHERE id = ?", (item_id,)
            ).fetchone()
        return dict(row) if row else None

    def delete_improvement(self, item_id: str) -> bool:
        """개선방안을 삭제한다.

        Args:
            item_id: 개선방안 ID
        Returns:
            삭제 성공 여부
        """
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM improvements WHERE id = ?", (item_id,))
        return cursor.rowcount > 0

    def get_incidents_filtered(
        self, status: str | None = None, q: str | None = None,
        limit: int = 20, offset: int = 0
    ) -> tuple[list, int]:
        """필터·페이지네이션을 DB 레벨에서 처리하여 이력 목록과 전체 건수를 반환한다.

        Args:
            status: 상태 필터 (None이면 전체)
            q: 로그 파일명 검색어 (부분 일치)
            limit: 페이지당 항목 수
            offset: 페이지 오프셋
        Returns:
            (이력 리스트, 전체 건수) 튜플
        """
        where, params = [], []
        if status:
            where.append("r.status = ?")
            params.append(status)
        if q:
            where.append("r.log_filename LIKE ?")
            params.append(f"%{q}%")

        where_sql = f"WHERE {' AND '.join(where)}" if where else ""

        with self._connect() as conn:
            total = conn.execute(
                f"SELECT COUNT(*) FROM incident_reports r {where_sql}", params
            ).fetchone()[0]

            rows = conn.execute(
                f"""SELECT r.*, COUNT(g.id) AS generated_report_count
                    FROM incident_reports r
                    LEFT JOIN generated_reports g ON g.incident_id = r.id
                    {where_sql}
                    GROUP BY r.id
                    ORDER BY r.created_at DESC
                    LIMIT ? OFFSET ?""",
                params + [limit, offset],
            ).fetchall()

        return [dict(row) for row in rows], total

    def get_incidents_stats(self) -> dict:
        """상태별·AI 제공사별·일별 집계를 DB 쿼리로 반환한다.

        Returns:
            {"by_status": {...}, "by_provider": {...}, "total": int,
             "daily": [{"date": "YYYY-MM-DD", "total": N, "error": N, "ok": N}, ...]} 딕셔너리
        """
        with self._connect() as conn:
            status_rows = conn.execute(
                "SELECT status, COUNT(*) as cnt FROM incident_reports GROUP BY status"
            ).fetchall()
            provider_rows = conn.execute(
                "SELECT ai_provider, COUNT(*) as cnt FROM incident_reports GROUP BY ai_provider"
            ).fetchall()
            total = conn.execute("SELECT COUNT(*) FROM incident_reports").fetchone()[0]
            # 최근 30일 일별 집계 — 오류(error)/정상(completed+approved+pending) 구분
            daily_rows = conn.execute("""
                SELECT
                    substr(created_at, 1, 10) AS date,
                    COUNT(*) AS total,
                    SUM(CASE WHEN status = 'error' THEN 1 ELSE 0 END) AS error_cnt,
                    SUM(CASE WHEN status != 'error' THEN 1 ELSE 0 END) AS ok_cnt
                FROM incident_reports
                WHERE created_at >= date('now', '-29 days')
                GROUP BY date
                ORDER BY date ASC
            """).fetchall()

        return {
            "total": total,
            "by_status": {row["status"]: row["cnt"] for row in status_rows},
            "by_provider": {row["ai_provider"]: row["cnt"] for row in provider_rows},
            "daily": [
                {"date": r["date"], "total": r["total"], "error": r["error_cnt"], "ok": r["ok_cnt"]}
                for r in daily_rows
            ],
        }

    # ── Grafana 대시보드 관리 ──

    def create_grafana_dashboard(self, name: str, url: str) -> dict:
        """새 Grafana 대시보드를 등록하고 생성된 딕셔너리를 반환한다.

        Args:
            name: 대시보드 이름
            url: Grafana 대시보드 URL
        Returns:
            생성된 대시보드 딕셔너리
        """
        dash_id = str(uuid.uuid4())
        created_at = self._now()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO grafana_dashboards (id, name, url, created_at) VALUES (?, ?, ?, ?)",
                (dash_id, name, url, created_at),
            )
        return {"id": dash_id, "name": name, "url": url, "created_at": created_at}

    def get_grafana_dashboards(self) -> list:
        """등록된 Grafana 대시보드 목록을 등록순으로 반환한다.

        Returns:
            대시보드 딕셔너리 리스트
        """
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, name, url, created_at FROM grafana_dashboards ORDER BY created_at ASC"
            ).fetchall()
        return [dict(row) for row in rows]

    def delete_grafana_dashboard(self, dash_id: str) -> bool:
        """지정한 Grafana 대시보드를 삭제한다.

        Args:
            dash_id: 대시보드 UUID
        Returns:
            삭제 성공 여부
        """
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM grafana_dashboards WHERE id = ?", (dash_id,)
            )
        return cursor.rowcount > 0

    # ── report_types_new (보고서 양식 관리 신규 구현) ──

    _REPORT_TYPE_NEW_LIST_COLS = (
        "id, name, template_filename, template_file_mime, purpose, "
        "requirements, notes, audience, created_at, updated_at"
    )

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
            audience: 독자 대상 ("general" 실무자/일반, "executive" 비IT 임원·경영진 —
                실제 생성 시 AI 경로에서 전문 용어를 쉬운 말로 풀어쓰도록 지시하는 데 쓰임)
        Returns:
            생성된 타입 딕셔너리 (파일 바이트 제외)
        """
        type_id = str(uuid.uuid4())
        now = self._now()
        requirements_json = json.dumps(requirements, ensure_ascii=False)
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO report_types_new
                   (id, name, template_filename, template_file_bytes, template_file_mime,
                    purpose, requirements, notes, audience, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (type_id, name, filename, file_bytes, file_mime,
                 purpose, requirements_json, notes, audience, now, now),
            )
        return {
            "id": type_id, "name": name, "template_filename": filename,
            "template_file_mime": file_mime, "purpose": purpose,
            "requirements": requirements, "notes": notes, "audience": audience,
            "created_at": now, "updated_at": now,
        }

    def get_report_type_name_exists_new(self, name: str, exclude_id: str = "") -> bool:
        """보고서 타입명이 이미 존재하는지 확인한다.

        Args:
            name: 확인할 타입명
            exclude_id: 검사에서 제외할 타입 UUID (수정 시 자기 자신 제외)
        Returns:
            존재 여부
        """
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM report_types_new WHERE name = ? AND id != ?",
                (name, exclude_id),
            ).fetchone()
        return row is not None

    def get_report_types_new(self) -> list:
        """등록된 보고서 양식 목록을 최신순으로 반환한다 (파일 바이트 제외).

        Returns:
            타입 딕셔너리 리스트
        """
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT {self._REPORT_TYPE_NEW_LIST_COLS} "
                f"FROM report_types_new ORDER BY created_at DESC"
            ).fetchall()
        result = []
        for row in rows:
            d = dict(row)
            d["requirements"] = json.loads(d["requirements"] or "[]")
            result.append(d)
        return result

    def get_report_type_new(self, type_id: str) -> dict | None:
        """특정 보고서 양식을 반환한다 (파일 바이트 제외).

        Args:
            type_id: 타입 UUID
        Returns:
            타입 딕셔너리 또는 None
        """
        with self._connect() as conn:
            row = conn.execute(
                f"SELECT {self._REPORT_TYPE_NEW_LIST_COLS} "
                f"FROM report_types_new WHERE id = ?", (type_id,)
            ).fetchone()
        if not row:
            return None
        d = dict(row)
        d["requirements"] = json.loads(d["requirements"] or "[]")
        return d

    def get_report_type_template_bytes_new(self, type_id: str) -> dict | None:
        """보고서 양식의 원본 파일 바이트를 반환한다 (다운로드 전용).

        Args:
            type_id: 타입 UUID
        Returns:
            {"filename", "file_bytes", "file_mime"} 딕셔너리 또는 None
        """
        with self._connect() as conn:
            row = conn.execute(
                """SELECT template_filename AS filename, template_file_bytes AS file_bytes,
                          template_file_mime AS file_mime
                   FROM report_types_new WHERE id = ?""", (type_id,)
            ).fetchone()
        return dict(row) if row else None

    def update_report_type_name_new(self, type_id: str, name: str) -> dict | None:
        """보고서 양식의 타입명을 수정한다.

        Args:
            type_id: 타입 UUID
            name: 새 타입명
        Returns:
            수정된 타입 딕셔너리 또는 None
        """
        with self._connect() as conn:
            conn.execute(
                "UPDATE report_types_new SET name = ?, updated_at = ? WHERE id = ?",
                (name, self._now(), type_id),
            )
        return self.get_report_type_new(type_id)

    def delete_report_type_new(self, type_id: str):
        """보고서 양식과 연관된 완료 보고서·종합 분석 이력을 모두 삭제한다.

        Args:
            type_id: 타입 UUID
        """
        with self._connect() as conn:
            conn.execute("DELETE FROM completed_reports_new WHERE type_id = ?", (type_id,))
            conn.execute("DELETE FROM synthesis_history_new WHERE type_id = ?", (type_id,))
            conn.execute("DELETE FROM report_types_new WHERE id = ?", (type_id,))

    # ── completed_reports_new ──

    _COMPLETED_REPORT_NEW_LIST_COLS = (
        "id, type_id, filename, file_mime, is_mismatched, mismatch_reason, "
        "is_synthesized, analysis, uploaded_at"
    )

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
        report_id = str(uuid.uuid4())
        uploaded_at = self._now()
        analysis_json = json.dumps(analysis, ensure_ascii=False)
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO completed_reports_new
                   (id, type_id, filename, file_bytes, file_mime,
                    is_mismatched, mismatch_reason, is_synthesized, analysis, uploaded_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?)""",
                (report_id, type_id, filename, file_bytes, file_mime,
                 int(is_mismatched), mismatch_reason, analysis_json, uploaded_at),
            )
        return {
            "id": report_id, "type_id": type_id, "filename": filename,
            "file_mime": file_mime, "is_mismatched": is_mismatched,
            "mismatch_reason": mismatch_reason, "is_synthesized": False,
            "analysis": analysis, "uploaded_at": uploaded_at,
        }

    def get_completed_reports_new(self, type_id: str) -> list:
        """보고서 타입의 완료 보고서 목록을 등록순으로 반환한다 (파일 바이트 제외).

        Args:
            type_id: 타입 UUID
        Returns:
            완료 보고서 딕셔너리 리스트
        """
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT {self._COMPLETED_REPORT_NEW_LIST_COLS} "
                f"FROM completed_reports_new WHERE type_id = ? ORDER BY uploaded_at ASC",
                (type_id,),
            ).fetchall()
        result = []
        for row in rows:
            d = dict(row)
            d["is_mismatched"] = bool(d["is_mismatched"])
            d["is_synthesized"] = bool(d["is_synthesized"])
            d["analysis"] = json.loads(d["analysis"] or "{}")
            result.append(d)
        return result

    def get_completed_report_new(self, report_id: str) -> dict | None:
        """특정 완료 보고서를 반환한다 (파일 바이트 제외).

        Args:
            report_id: 완료 보고서 UUID
        Returns:
            완료 보고서 딕셔너리 또는 None
        """
        with self._connect() as conn:
            row = conn.execute(
                f"SELECT {self._COMPLETED_REPORT_NEW_LIST_COLS} "
                f"FROM completed_reports_new WHERE id = ?", (report_id,)
            ).fetchone()
        if not row:
            return None
        d = dict(row)
        d["is_mismatched"] = bool(d["is_mismatched"])
        d["is_synthesized"] = bool(d["is_synthesized"])
        d["analysis"] = json.loads(d["analysis"] or "{}")
        return d

    def get_completed_report_bytes_new(self, report_id: str) -> dict | None:
        """완료 보고서의 원본 파일 바이트를 반환한다 (다운로드 전용).

        Args:
            report_id: 완료 보고서 UUID
        Returns:
            {"filename", "file_bytes", "file_mime"} 딕셔너리 또는 None
        """
        with self._connect() as conn:
            row = conn.execute(
                """SELECT filename, file_bytes, file_mime
                   FROM completed_reports_new WHERE id = ?""", (report_id,)
            ).fetchone()
        return dict(row) if row else None

    def delete_completed_report_new(self, report_id: str) -> bool:
        """완료 보고서를 삭제한다.

        Args:
            report_id: 완료 보고서 UUID
        Returns:
            삭제 성공 여부
        """
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM completed_reports_new WHERE id = ?", (report_id,)
            )
        return cursor.rowcount > 0

    def get_non_mismatched_completed_reports_new_asc(self, type_id: str) -> list:
        """양식과 일치하는 완료 보고서 목록을 등록순으로 반환한다 (종합 분석 대상).

        Args:
            type_id: 타입 UUID
        Returns:
            완료 보고서 딕셔너리 리스트 (파일 바이트 제외)
        """
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT {self._COMPLETED_REPORT_NEW_LIST_COLS} "
                f"FROM completed_reports_new WHERE type_id = ? AND is_mismatched = 0 "
                f"ORDER BY uploaded_at ASC",
                (type_id,),
            ).fetchall()
        result = []
        for row in rows:
            d = dict(row)
            d["is_mismatched"] = bool(d["is_mismatched"])
            d["is_synthesized"] = bool(d["is_synthesized"])
            d["analysis"] = json.loads(d["analysis"] or "{}")
            result.append(d)
        return result

    def mark_completed_report_new_synthesized(self, report_id: str):
        """완료 보고서를 종합 분석 반영 완료 상태로 표시한다.

        Args:
            report_id: 완료 보고서 UUID
        """
        with self._connect() as conn:
            conn.execute(
                "UPDATE completed_reports_new SET is_synthesized = 1 WHERE id = ?",
                (report_id,),
            )

    # ── synthesis_history_new ──

    def create_synthesis_new(self, type_id: str, content: dict, based_on_count: int) -> dict:
        """종합 분석 결과를 이력에 누적 저장한다.

        Args:
            type_id: 타입 UUID
            content: 종합 분석 결과 딕셔너리
            based_on_count: 이 종합 분석이 반영한 누적 완료 보고서 건수
        Returns:
            생성된 종합 분석 딕셔너리
        """
        synthesis_id = str(uuid.uuid4())
        created_at = self._now()
        content_json = json.dumps(content, ensure_ascii=False)
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO synthesis_history_new
                   (id, type_id, based_on_count, content, created_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (synthesis_id, type_id, based_on_count, content_json, created_at),
            )
        return {
            "id": synthesis_id, "type_id": type_id, "based_on_count": based_on_count,
            "content": content, "created_at": created_at,
        }

    def get_synthesis_history_new(self, type_id: str) -> list:
        """보고서 타입의 종합 분석 이력을 최신순으로 반환한다.

        Args:
            type_id: 타입 UUID
        Returns:
            종합 분석 딕셔너리 리스트
        """
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT id, type_id, based_on_count, content, created_at
                   FROM synthesis_history_new WHERE type_id = ? ORDER BY created_at DESC""",
                (type_id,),
            ).fetchall()
        result = []
        for row in rows:
            d = dict(row)
            d["content"] = json.loads(d["content"] or "{}")
            result.append(d)
        return result

    def get_latest_synthesis_new(self, type_id: str) -> dict | None:
        """보고서 타입의 최신 종합 분석 결과를 반환한다.

        Args:
            type_id: 타입 UUID
        Returns:
            종합 분석 딕셔너리 또는 None
        """
        history = self.get_synthesis_history_new(type_id)
        return history[0] if history else None

    def delete_synthesis_new(self, type_id: str):
        """보고서 타입의 종합 분석 이력을 모두 삭제하고 완료 보고서의 반영 상태를 되돌린다.

        Args:
            type_id: 타입 UUID
        """
        with self._connect() as conn:
            conn.execute("DELETE FROM synthesis_history_new WHERE type_id = ?", (type_id,))
            conn.execute(
                "UPDATE completed_reports_new SET is_synthesized = 0 WHERE type_id = ?",
                (type_id,),
            )
