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

                CREATE TABLE IF NOT EXISTS report_type_files (
                    id TEXT PRIMARY KEY,
                    type_id TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    template_content TEXT NOT NULL,
                    requirements TEXT NOT NULL DEFAULT '[]',
                    uploaded_at TEXT NOT NULL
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
                    uploaded_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS synthesis_history (
                    id TEXT PRIMARY KEY,
                    type_id TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
            """)
            # 기존 DB 호환: report_types에 신규 컬럼 없으면 추가
            for col, default in [("requirements", "[]"), ("req_hash", ""), ("template_id", "")]:
                try:
                    conn.execute(
                        f"ALTER TABLE report_types ADD COLUMN {col} TEXT NOT NULL DEFAULT '{default}'"
                    )
                except Exception:
                    pass
            # 기존 DB 호환: incident_reports에 신규 컬럼 없으면 추가
            for col in [
                ("error_type", "TEXT DEFAULT ''"),
                ("severity", "TEXT DEFAULT ''"),
                ("log_file_bytes", "BLOB"),
                ("log_file_mime", "TEXT DEFAULT ''"),
                ("resolution", "TEXT DEFAULT NULL"),
                ("rag_context", "TEXT DEFAULT NULL"),
                ("resolver_role", "TEXT DEFAULT NULL"),
                ("resolved_at", "TEXT DEFAULT NULL"),
                ("guide_url", "TEXT DEFAULT NULL"),
            ]:
                try:
                    conn.execute(f"ALTER TABLE incident_reports ADD COLUMN {col[0]} {col[1]}")
                except Exception:
                    pass
            # 기존 DB 호환: generated_reports에 신규 컬럼 없으면 추가
            for col in [
                ("file_bytes", "BLOB"),
                ("file_mime", "TEXT DEFAULT ''"),
                ("file_ext", "TEXT DEFAULT '.txt'"),
                ("ai_provider", "TEXT DEFAULT ''"),
                ("display_name", "TEXT DEFAULT ''"),
            ]:
                try:
                    conn.execute(f"ALTER TABLE generated_reports ADD COLUMN {col[0]} {col[1]}")
                except Exception:
                    pass
            # 기존 DB 호환: completed_reports에 is_synthesized 컬럼 없으면 추가
            try:
                conn.execute("ALTER TABLE completed_reports ADD COLUMN is_synthesized INTEGER NOT NULL DEFAULT 0")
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
            data: log_filename, ai_provider, status, analysis_result, report_content,
                  log_file_bytes (선택), log_file_mime (선택)
        Returns:
            생성된 이력 ID
        """
        incident_id = data.get("id") or str(uuid.uuid4())
        analysis = data.get("analysis_result") or {}
        error_type = analysis.get("error_type", "") if isinstance(analysis, dict) else ""
        severity = analysis.get("severity", "") if isinstance(analysis, dict) else ""
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO incident_reports
                   (id, created_at, log_filename, ai_provider, status,
                    analysis_result, report_content, error_type, severity,
                    log_file_bytes, log_file_mime)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    incident_id,
                    self._now(),
                    data["log_filename"],
                    data["ai_provider"],
                    data["status"],
                    json.dumps(analysis, ensure_ascii=False),
                    data.get("report_content"),
                    error_type,
                    severity,
                    data.get("log_file_bytes"),
                    data.get("log_file_mime", ""),
                ),
            )
        return incident_id

    def get_incidents(self) -> list:
        """장애 분석 이력 목록을 최신순으로 반환한다 (보고서 건수, 로그 파일 존재 여부 포함).

        Returns:
            이력 딕셔너리 리스트 (log_file_bytes 제외)
        """
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT r.id, r.created_at, r.log_filename, r.ai_provider, r.status,
                          r.analysis_result, r.report_content, r.error_type, r.severity,
                          CASE WHEN r.log_file_bytes IS NOT NULL AND length(r.log_file_bytes) > 0
                               THEN 1 ELSE 0 END AS has_log_file,
                          COUNT(g.id) AS generated_report_count
                   FROM incident_reports r
                   LEFT JOIN generated_reports g ON g.incident_id = r.id
                   GROUP BY r.id
                   ORDER BY r.created_at DESC"""
            ).fetchall()
        return [dict(row) for row in rows]

    def get_incident(self, incident_id: str) -> dict | None:
        """특정 장애 분석 이력을 반환한다 (log_file_bytes 제외).

        Args:
            incident_id: 이력 UUID
        Returns:
            이력 딕셔너리 또는 None
        """
        with self._connect() as conn:
            row = conn.execute(
                """SELECT id, created_at, log_filename, ai_provider, status,
                          analysis_result, report_content, error_type, severity,
                          CASE WHEN log_file_bytes IS NOT NULL AND length(log_file_bytes) > 0
                               THEN 1 ELSE 0 END AS has_log_file
                   FROM incident_reports WHERE id = ?""",
                (incident_id,),
            ).fetchone()
        return dict(row) if row else None

    def get_incident_log_bytes(self, incident_id: str) -> dict | None:
        """특정 이력의 원본 로그 파일 바이트를 반환한다 (다운로드용).

        Args:
            incident_id: 이력 UUID
        Returns:
            {log_filename, log_file_bytes, log_file_mime} 딕셔너리 또는 None
        """
        with self._connect() as conn:
            row = conn.execute(
                "SELECT log_filename, log_file_bytes, log_file_mime FROM incident_reports WHERE id = ?",
                (incident_id,),
            ).fetchone()
        return dict(row) if row else None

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

    def delete_incident(self, incident_id: str):
        """장애 분석 이력과 연관된 모든 데이터를 삭제한다.

        Args:
            incident_id: 이력 UUID
        """
        with self._connect() as conn:
            conn.execute("DELETE FROM generated_reports WHERE incident_id = ?", (incident_id,))
            conn.execute("DELETE FROM improvements WHERE incident_id = ?", (incident_id,))
            conn.execute("DELETE FROM incident_reports WHERE id = ?", (incident_id,))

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
        """등록된 보고서 타입 목록을 최신순으로 반환한다 (형식 파일명 포함).

        Returns:
            타입 딕셔너리 리스트
        """
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT t.id, t.name, t.created_at,
                          tmpl.filename AS template_filename,
                          tmpl.id AS template_id
                   FROM report_types t
                   LEFT JOIN report_type_templates tmpl ON tmpl.type_id = t.id
                   ORDER BY t.created_at DESC"""
            ).fetchall()
        return [dict(row) for row in rows]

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
            conn.execute("DELETE FROM report_type_files WHERE type_id = ?", (type_id,))
            conn.execute("DELETE FROM report_type_templates WHERE type_id = ?", (type_id,))
            conn.execute("DELETE FROM completed_reports WHERE type_id = ?", (type_id,))
            conn.execute("DELETE FROM synthesis_history WHERE type_id = ?", (type_id,))
            conn.execute("DELETE FROM generated_reports WHERE report_type_id = ?", (type_id,))
            conn.execute("DELETE FROM report_types WHERE id = ?", (type_id,))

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
        import json as _json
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
                 file_mime, _json.dumps(analysis, ensure_ascii=False), now),
            )
        return type_id, template_id

    def get_template_by_type(self, type_id: str) -> dict | None:
        """보고서 타입의 형식 파일 정보를 반환한다 (file_bytes 제외, JSON 직렬화 안전).

        Args:
            type_id: 보고서 타입 UUID
        Returns:
            형식 파일 딕셔너리 또는 None
        """
        import json as _json
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, type_id, filename, file_mime, analysis, uploaded_at FROM report_type_templates WHERE type_id = ?",
                (type_id,)
            ).fetchone()
        if not row:
            return None
        d = dict(row)
        try:
            d["analysis"] = _json.loads(d["analysis"])
        except Exception:
            d["analysis"] = {}
        return d

    # ── completed_reports ──

    def create_completed_report(
        self, type_id: str, filename: str, file_bytes: bytes,
        file_mime: str, analysis: dict, is_mismatched: bool
    ) -> dict:
        """완료 보고서를 저장하고 레코드를 반환한다 (file_bytes 제외).

        Args:
            type_id: 보고서 타입 UUID
            filename: 파일명
            file_bytes: 원본 파일 바이트
            file_mime: MIME 타입
            analysis: AI 분석 결과 딕셔너리
            is_mismatched: 타입 불일치 여부
        Returns:
            생성된 레코드 딕셔너리
        """
        import json as _json
        report_id = str(uuid.uuid4())
        uploaded_at = self._now()
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO completed_reports
                   (id, type_id, filename, file_bytes, file_mime, analysis, is_mismatched, uploaded_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (report_id, type_id, filename, file_bytes, file_mime,
                 _json.dumps(analysis, ensure_ascii=False),
                 1 if is_mismatched else 0, uploaded_at),
            )
        return {
            "id": report_id,
            "type_id": type_id,
            "filename": filename,
            "file_mime": file_mime,
            "analysis": analysis,
            "is_mismatched": is_mismatched,
            "uploaded_at": uploaded_at,
        }

    def get_completed_reports(self, type_id: str) -> list:
        """보고서 타입의 완료 보고서 목록을 최신순으로 반환한다 (file_bytes 제외).

        Args:
            type_id: 보고서 타입 UUID
        Returns:
            완료 보고서 딕셔너리 리스트
        """
        import json as _json
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT id, type_id, filename, file_mime, analysis, is_mismatched, is_synthesized, uploaded_at
                   FROM completed_reports WHERE type_id = ?
                   ORDER BY uploaded_at DESC""",
                (type_id,),
            ).fetchall()
        result = []
        for row in rows:
            d = dict(row)
            try:
                d["analysis"] = _json.loads(d["analysis"])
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
        import json as _json
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, type_id, filename, file_mime, analysis, is_mismatched, is_synthesized, uploaded_at FROM completed_reports WHERE id = ?",
                (report_id,),
            ).fetchone()
        if not row:
            return None
        d = dict(row)
        try:
            d["analysis"] = _json.loads(d["analysis"])
        except Exception:
            d["analysis"] = {}
        d["is_mismatched"] = bool(d["is_mismatched"])
        d["is_synthesized"] = bool(d.get("is_synthesized", 0))
        return d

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

    def get_completed_report_bytes(self, report_id: str) -> dict | None:
        """완료 보고서의 파일 바이트와 메타 정보를 반환한다 (다운로드용).

        Args:
            report_id: 완료 보고서 UUID
        Returns:
            {"file_bytes": bytes, "filename": str, "file_mime": str} 또는 None
        """
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, filename, file_bytes, file_mime FROM completed_reports WHERE id = ?",
                (report_id,),
            ).fetchone()
        return dict(row) if row else None

    def get_template_bytes(self, type_id: str) -> dict | None:
        """형식 파일의 바이트와 메타 정보를 반환한다 (다운로드용).

        Args:
            type_id: 보고서 타입 UUID
        Returns:
            {"file_bytes": bytes, "filename": str, "file_mime": str} 또는 None
        """
        with self._connect() as conn:
            row = conn.execute(
                "SELECT filename, file_bytes, file_mime FROM report_type_templates WHERE type_id = ?",
                (type_id,),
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

    def get_completed_analyses(self, type_id: str) -> list:
        """보고서 타입의 완료 보고서 분석 결과 목록을 반환한다 (종합 분석용).
        양식 불일치(is_mismatched) 보고서는 제외한다.

        Args:
            type_id: 보고서 타입 UUID
        Returns:
            분석 딕셔너리 리스트
        """
        import json as _json
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT analysis FROM completed_reports WHERE type_id = ? AND (is_mismatched IS NULL OR is_mismatched = 0) ORDER BY uploaded_at ASC",
                (type_id,),
            ).fetchall()
        result = []
        for row in rows:
            try:
                result.append(_json.loads(row["analysis"]))
            except Exception:
                pass
        return result

    # ── synthesis_history ──

    def create_synthesis(self, type_id: str, content: dict, replace: bool = False) -> dict:
        """종합 분석 결과를 저장하고 반환한다.

        Args:
            type_id: 보고서 타입 UUID
            content: 종합 분석 딕셔너리
            replace: True이면 기존 히스토리를 모두 삭제 후 저장 (재시도 시 사용)
        Returns:
            생성된 히스토리 레코드 딕셔너리
        """
        import json as _json
        hist_id = str(uuid.uuid4())
        created_at = self._now()
        with self._connect() as conn:
            if replace:
                conn.execute("DELETE FROM synthesis_history WHERE type_id = ?", (type_id,))
            conn.execute(
                "INSERT INTO synthesis_history (id, type_id, content, created_at) VALUES (?, ?, ?, ?)",
                (hist_id, type_id, _json.dumps(content, ensure_ascii=False), created_at),
            )
        return {"id": hist_id, "type_id": type_id, "content": content, "created_at": created_at}

    def get_synthesis_history(self, type_id: str) -> list:
        """보고서 타입의 종합 분석 히스토리를 최신순으로 반환한다.

        Args:
            type_id: 보고서 타입 UUID
        Returns:
            히스토리 딕셔너리 리스트
        """
        import json as _json
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, type_id, content, created_at FROM synthesis_history WHERE type_id = ? ORDER BY created_at DESC",
                (type_id,),
            ).fetchall()
        result = []
        for row in rows:
            d = dict(row)
            try:
                d["content"] = _json.loads(d["content"])
            except Exception:
                d["content"] = {}
            result.append(d)
        return result

    def find_type_by_hash(self, req_hash: str) -> dict | None:
        """req_hash가 일치하는 보고서 타입을 반환한다.

        Args:
            req_hash: 요구사항 필드명 해시 (8자리)
        Returns:
            타입 딕셔너리 또는 None
        """
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM report_types WHERE req_hash = ?", (req_hash,)
            ).fetchone()
        return dict(row) if row else None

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
        import json as _json
        type_id = str(uuid.uuid4())
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO report_types (id, name, template_content, requirements, req_hash, created_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (type_id, name, content, _json.dumps(requirements, ensure_ascii=False),
                 req_hash, self._now()),
            )
        return type_id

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
        import json as _json
        file_id = str(uuid.uuid4())
        uploaded_at = self._now()
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO report_type_files (id, type_id, filename, template_content, requirements, uploaded_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (file_id, type_id, filename, content,
                 _json.dumps(requirements, ensure_ascii=False), uploaded_at),
            )
        return {
            "id": file_id,
            "type_id": type_id,
            "filename": filename,
            "requirements": requirements,
            "uploaded_at": uploaded_at,
        }

    def get_type_files(self, type_id: str) -> list:
        """보고서 타입에 속한 파일 목록을 최신순으로 반환한다.

        Args:
            type_id: 보고서 타입 UUID
        Returns:
            파일 레코드 딕셔너리 리스트 (requirements 포함)
        """
        import json as _json
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT id, type_id, filename, requirements, uploaded_at
                   FROM report_type_files WHERE type_id = ?
                   ORDER BY uploaded_at ASC""",
                (type_id,),
            ).fetchall()
        result = []
        for row in rows:
            d = dict(row)
            try:
                d["requirements"] = _json.loads(d["requirements"])
            except Exception:
                d["requirements"] = []
            result.append(d)
        return result

    def get_type_file(self, file_id: str) -> dict | None:
        """특정 파일 레코드를 반환한다 (template_content 포함).

        Args:
            file_id: 파일 UUID
        Returns:
            파일 레코드 딕셔너리 또는 None
        """
        import json as _json
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM report_type_files WHERE id = ?", (file_id,)
            ).fetchone()
        if not row:
            return None
        d = dict(row)
        try:
            d["requirements"] = _json.loads(d["requirements"])
        except Exception:
            d["requirements"] = []
        return d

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

    # ── generated_reports ──

    def create_generated_report(
        self, incident_id: str, type_id: str, type_name: str, content: str,
        file_bytes: bytes | None = None, file_mime: str = "",
        file_ext: str = ".txt", ai_provider: str = "", display_name: str = "",
    ) -> dict:
        """생성된 보고서를 저장하고 반환한다.

        Args:
            incident_id: 장애 이력 UUID
            type_id: 보고서 타입 UUID
            type_name: 보고서 타입명 스냅샷
            content: 보고서 전문 텍스트
            file_bytes: 생성된 파일 바이너리 (다운로드용)
            file_mime: 파일 MIME 타입
            file_ext: 파일 확장자 (.txt, .docx, .xlsx)
            ai_provider: 생성에 사용한 AI 제공사
            display_name: 목록 표시용 파일명 (확장자 포함)
        Returns:
            저장된 보고서 딕셔너리
        """
        gen_id = str(uuid.uuid4())
        created_at = self._now()
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO generated_reports
                   (id, incident_id, report_type_id, report_type_name, content, created_at,
                    file_bytes, file_mime, file_ext, ai_provider, display_name)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (gen_id, incident_id, type_id, type_name, content, created_at,
                 file_bytes, file_mime, file_ext, ai_provider, display_name),
            )
        return {
            "id": gen_id,
            "incident_id": incident_id,
            "report_type_id": type_id,
            "report_type_name": type_name,
            "display_name": display_name,
            "file_ext": file_ext,
            "ai_provider": ai_provider,
            "created_at": created_at,
        }

    def get_generated_report_bytes(self, gen_id: str) -> dict | None:
        """생성된 보고서의 파일 바이트와 메타 정보를 반환한다 (다운로드용).

        Args:
            gen_id: 생성된 보고서 UUID
        Returns:
            {file_bytes, file_mime, file_ext, report_type_name, analysis_result} 딕셔너리 또는 None
        """
        with self._connect() as conn:
            row = conn.execute(
                """SELECT g.file_bytes, g.file_mime, g.file_ext, g.report_type_name,
                          g.content, i.analysis_result
                   FROM generated_reports g
                   LEFT JOIN incident_reports i ON i.id = g.incident_id
                   WHERE g.id = ?""",
                (gen_id,),
            ).fetchone()
        return dict(row) if row else None

    def get_generated_reports(self, incident_id: str) -> list:
        """특정 장애 이력의 생성된 보고서 목록을 반환한다.

        Args:
            incident_id: 장애 이력 UUID
        Returns:
            보고서 딕셔너리 리스트 (content 제외)
        """
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT id, incident_id, report_type_id, report_type_name,
                          display_name, file_ext, created_at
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
                """SELECT id, incident_id, report_type_id, report_type_name,
                          content, created_at, file_mime, file_ext, ai_provider
                   FROM generated_reports WHERE id = ? AND incident_id = ?""",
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
        """상태별·AI 제공사별 집계를 DB 쿼리로 반환한다.

        Returns:
            {"by_status": {...}, "by_provider": {...}, "total": int} 딕셔너리
        """
        with self._connect() as conn:
            status_rows = conn.execute(
                "SELECT status, COUNT(*) as cnt FROM incident_reports GROUP BY status"
            ).fetchall()
            provider_rows = conn.execute(
                "SELECT ai_provider, COUNT(*) as cnt FROM incident_reports GROUP BY ai_provider"
            ).fetchall()
            total = conn.execute("SELECT COUNT(*) FROM incident_reports").fetchone()[0]

        return {
            "total": total,
            "by_status": {row["status"]: row["cnt"] for row in status_rows},
            "by_provider": {row["ai_provider"]: row["cnt"] for row in provider_rows},
        }
